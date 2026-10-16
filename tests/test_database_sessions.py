from unittest.mock import MagicMock, patch
import pytest
from mysql.connector import errors
from app import database


def test_business_transaction_commits_once_and_reuses_connection():
    conn=MagicMock()
    with patch.object(database,"get_connection",return_value=conn):
        with database.transaction():
            database.execute_query("INSERT INTO example VALUES (%s)",(1,),fetch=False)
            with database.transaction():
                database.execute_update("UPDATE example SET value=%s",(2,))
    conn.commit.assert_called_once()
    conn.rollback.assert_not_called()
    conn.close.assert_called_once()


def test_failed_business_operation_rolls_back_and_resets_context():
    conn=MagicMock()
    with patch.object(database,"get_connection",return_value=conn):
        with pytest.raises(ValueError):
            with database.transaction():
                database.execute_query("INSERT INTO example VALUES (%s)",(1,),fetch=False)
                raise ValueError("force rollback")
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()
    assert database._conn_var.get() is None


def test_locking_policy_read_is_never_cached():
    conn=MagicMock()
    conn.cursor.return_value.fetchall.return_value=[{"consumer_type":"domestic"}]
    with patch.object(database,"get_connection",return_value=conn):
        database.execute_query("SELECT * FROM priority_policies FOR UPDATE")
        database.execute_query("SELECT * FROM priority_policies FOR UPDATE")
    assert conn.cursor.return_value.execute.call_count==2


def test_exhausted_pool_does_not_create_unbounded_replacement_pools():
    pool=MagicMock()
    pool.get_connection.side_effect=errors.PoolError("Pool exhausted")
    with patch.object(database,"_get_pool",return_value=pool) as get_pool:
        with pytest.raises(errors.PoolError):
            database.get_connection()
    get_pool.assert_called_once()


def test_failed_reconnect_returns_the_borrowed_connection():
    pool=MagicMock()
    conn=pool.get_connection.return_value
    conn.ping.side_effect=errors.InterfaceError("Unavailable")
    with patch.object(database,"_get_pool",return_value=pool):
        with pytest.raises(errors.InterfaceError):
            database.get_connection()
    conn.close.assert_called_once()
