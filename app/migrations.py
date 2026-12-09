"""Explicit, additive MySQL migration runner. Never invoked from HTTP requests."""
import argparse
import importlib.util
import hashlib
from pathlib import Path
from app.database import execute_query, db_session

ROOT = Path(__file__).resolve().parent.parent / "migrations" / "versions"


def identifier(value):
    if not value.replace("_", "").isalnum():
        raise ValueError("Invalid migration identifier")
    return "`" + value + "`"


def add_column(table, column, definition):
    exists = execute_query(f"SHOW COLUMNS FROM {identifier(table)} LIKE %s", (column,))
    if not exists:
        execute_query(f"ALTER TABLE {identifier(table)} ADD COLUMN {identifier(column)} {definition}", fetch=False)


def add_index(table, name, columns, unique=False):
    existing = execute_query(f"SHOW INDEX FROM {identifier(table)} WHERE Key_name = %s", (name,))
    if not existing:
        column_sql = ",".join(identifier(c.strip()) for c in (columns.split(",") if isinstance(columns, str) else columns))
        execute_query(f"CREATE {'UNIQUE ' if unique else ''}INDEX {identifier(name)} ON {identifier(table)} ({column_sql})", fetch=False)


def run(check=False):
    # MySQL DDL commits implicitly. Each revision must be replayable after partial failure.
    with db_session() as conn:
        if execute_query("SELECT GET_LOCK('lpg_schema_migrations', 30) AS acquired")[0]["acquired"] != 1:
            raise RuntimeError("Another migration is running.")
        try:
            execute_query("CREATE TABLE IF NOT EXISTS schema_migrations (version VARCHAR(100) PRIMARY KEY, checksum CHAR(64) NOT NULL, applied_at DATETIME DEFAULT CURRENT_TIMESTAMP)", fetch=False)
            done = {r["version"]: r["checksum"] for r in execute_query("SELECT version, checksum FROM schema_migrations")}
            pending = []
            for path in sorted(ROOT.glob("v*.py")):
                checksum = hashlib.sha256(path.read_bytes()).hexdigest()
                if path.stem in done:
                    if done[path.stem] != checksum:
                        raise RuntimeError(f"Applied migration {path.stem} changed; add a new revision.")
                    continue
                pending.append(path.stem)
                if check:
                    continue
                spec = importlib.util.spec_from_file_location(path.stem, path)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                module.migrate(execute_query, add_column, add_index)
                execute_query("INSERT INTO schema_migrations(version,checksum) VALUES (%s,%s)", (path.stem, checksum), fetch=False)
                conn.commit()
                print(f"Applied {path.stem}")
            if check:
                print("Pending: " + (", ".join(pending) or "none"))
            return pending
        finally:
            execute_query("SELECT RELEASE_LOCK('lpg_schema_migrations')")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    run(parser.parse_args().check)
