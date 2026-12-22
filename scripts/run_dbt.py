#!/usr/bin/env python3
"""Run dbt build against the same database the pipeline uses.

With DATABASE_URL set, connection parts come from it. Otherwise the embedded
pgserver PostgreSQL is used: its URI carries the unix socket directory as
host, which the dbt postgres adapter accepts.
"""
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse, parse_qs

ROOT = Path(__file__).resolve().parent.parent


def env_for_db():
    env = dict(os.environ)
    url = os.environ.get("DATABASE_URL")
    if not url:
        import pgserver
        pgdata = os.environ.get("FRAUD_PGDATA", str(ROOT / ".pgdata"))
        url = pgserver.get_server(pgdata).get_uri()
    parts = urlparse(url)
    query = parse_qs(parts.query)
    host = unquote(query["host"][0]) if "host" in query else (parts.hostname or "localhost")
    env.update({
        "DBT_PG_HOST": host,
        "DBT_PG_PORT": str(parts.port or 5432),
        "DBT_PG_USER": unquote(parts.username or "postgres"),
        "DBT_PG_PASSWORD": unquote(parts.password or ""),
        "DBT_PG_DBNAME": parts.path.lstrip("/") or "postgres",
    })
    return env


def main():
    args = sys.argv[1:] or ["build"]
    cmd = [sys.executable, "-m", "dbt.cli.main", *args,
           "--project-dir", str(ROOT / "dbt"),
           "--profiles-dir", str(ROOT / "dbt")]
    print("Running:", " ".join(cmd))
    raise SystemExit(subprocess.call(cmd, env=env_for_db()))


if __name__ == "__main__":
    main()
