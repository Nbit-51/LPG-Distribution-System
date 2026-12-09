from mysql.connector import pooling
import logging
import time
import contextvars
import threading
from contextlib import contextmanager

logger = logging.getLogger(__name__)

_pool = None
_pool_lock = threading.Lock()
# ContextVar to hold a connection for request-scoped connection reuse / transactions
_conn_var = contextvars.ContextVar("db_connection", default=None)

# Thread-safe bounded cache for static configurations + idle-ping tracking
_static_cache_lock = threading.Lock()
_static_cache = {}
_static_cache_expiry = {}
MAX_STATIC_CACHE = 128

_conn_last_used = {}
PING_INTERVAL_SECONDS = 30.0


def invalidate_static_cache():
    with _static_cache_lock:
        _static_cache.clear()
        _static_cache_expiry.clear()


def _conn_identity(conn):
    raw_dict = getattr(conn, "__dict__", None)
    if isinstance(raw_dict, dict) and "_cnx" in raw_dict:
        return id(raw_dict["_cnx"])
    return id(conn)

def _get_pool():
    with _pool_lock:
        return _initialize_pool()


def _initialize_pool():
    global _pool
    if _pool is None:
        from app.config import settings
        pool_kwargs = dict(
            pool_name="lpg_pool",
            pool_size=settings.db_pool_size,
            host=settings.db_host,
            port=settings.db_port,
            database=settings.db_name,
            user=settings.db_user,
            password=settings.db_password,
            autocommit=False,
            connection_timeout=8,
            pool_reset_session=True,  # Reset session state on return
            use_pure=False,           # Disable pure Python mode for better C-based performance (falls back to pure if C extensions not present)
        )
        # Enable SSL for cloud databases (non-localhost)
        if settings.db_host not in ("localhost", "127.0.0.1"):
            pool_kwargs["ssl_disabled"] = False
        _pool = pooling.MySQLConnectionPool(**pool_kwargs)
    return _pool

def get_connection():
    """Reconnect stale sessions without replacing an exhausted, bounded pool."""
    conn = _get_pool().get_connection()
    ident = _conn_identity(conn)
    now = time.monotonic()
    with _pool_lock:
        last_used = _conn_last_used.get(ident, 0.0)
    if now - last_used <= PING_INTERVAL_SECONDS:
        return conn
    try:
        conn.ping(reconnect=True, attempts=2, delay=1)
        with _pool_lock:
            _conn_last_used[ident] = time.monotonic()
        return conn
    except Exception:
        with _pool_lock:
            _conn_last_used.pop(ident, None)
        conn.close()
        raise

@contextmanager
def db_session(autocommit=True):
    """
    Context manager to reuse a single database connection.
    If already inside a session, reuses the existing connection.
    Otherwise, starts a new transaction/connection block.
    """
    conn = _conn_var.get()
    if conn is not None:
        # Already inside a session
        yield conn
        return

    conn = get_connection()
    token = _conn_var.set(conn)
    try:
        yield conn
        if autocommit:
            conn.commit()
        with _pool_lock:
            _conn_last_used[_conn_identity(conn)] = time.monotonic()
    except Exception:
        with _pool_lock:
            _conn_last_used.pop(_conn_identity(conn), None)
        conn.rollback()
        raise
    finally:
        _conn_var.reset(token)
        try:
            conn.close()
        except Exception:
            pass

def execute_query(query, params=(), fetch=True):
    # Intercept static configuration queries to bypass DB call and reduce latency
    clean_query = " ".join(query.lower().split())
    is_cacheable = fetch and clean_query.startswith("select") and "for update" not in clean_query and _conn_var.get() is None and any(
        table in clean_query 
        for table in ["booking_restrictions", "priority_policies"]
    )
    
    if is_cacheable:
        cache_key = (query, tuple(params))
        now = time.time()
        with _static_cache_lock:
            if cache_key in _static_cache and now < _static_cache_expiry.get(cache_key, 0):
                return _static_cache[cache_key]

    # Check if inside an active session/transaction
    active_conn = _conn_var.get()
    if active_conn is not None:
        cursor = active_conn.cursor(dictionary=True)
        try:
            cursor.execute(query, params)
            if fetch:
                res = cursor.fetchall()
                if is_cacheable:
                    with _static_cache_lock:
                        if len(_static_cache) >= MAX_STATIC_CACHE:
                            _static_cache.clear()
                            _static_cache_expiry.clear()
                        _static_cache[cache_key] = res
                        _static_cache_expiry[cache_key] = time.time() + 30.0
                return res
            else:
                return cursor.lastrowid
        finally:
            cursor.close()
    
    # Otherwise, open a short-lived connection
    conn = get_connection()
    cursor = None
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(query, params)
        if fetch:
            res = cursor.fetchall()
            conn.commit()
            with _pool_lock:
                _conn_last_used[_conn_identity(conn)] = time.monotonic()
            if is_cacheable:
                with _static_cache_lock:
                    if len(_static_cache) >= MAX_STATIC_CACHE:
                        _static_cache.clear()
                        _static_cache_expiry.clear()
                    _static_cache[cache_key] = res
                    _static_cache_expiry[cache_key] = time.time() + 30.0
            return res
        else:
            conn.commit()
            with _pool_lock:
                _conn_last_used[_conn_identity(conn)] = time.monotonic()
            return cursor.lastrowid
    except Exception:
        with _pool_lock:
            _conn_last_used.pop(_conn_identity(conn), None)
        conn.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        conn.close()


@contextmanager
def transaction():
    """Keep locks and every write in a business operation on one connection."""
    with db_session(autocommit=True) as conn:
        yield conn


def execute_update(query, params=()):
    """Return affected rows for guarded state transitions and conditional updates."""
    with transaction() as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(query, params)
            return cursor.rowcount
        finally:
            cursor.close()

def call_procedure(proc_name, args=()):
    active_conn = _conn_var.get()
    if active_conn is not None:
        cursor = active_conn.cursor(dictionary=True)
        try:
            cursor.callproc(proc_name, args)
            results = []
            for rs in cursor.stored_results():
                results.extend(rs.fetchall())
            return results
        finally:
            cursor.close()

    conn = get_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.callproc(proc_name, args)
        conn.commit()
        results = []
        for rs in cursor.stored_results():
            results.extend(rs.fetchall())
        return results
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()

def health_check():
    """Quick DB connectivity test — used for keep-alive pings."""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        cursor.fetchone()
        cursor.close()
        conn.close()
        return True
    except Exception:
        return False

