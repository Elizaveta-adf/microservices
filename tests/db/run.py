"""Run only against a unique, disposable schema. Never change public data."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg import sql
from opentelemetry import trace


def run(service, sql_dir):
    sys.path.insert(0, str(Path.cwd()))
    schema = "test_" + uuid4().hex
    script, = Path(sql_dir).glob(f"*-{service}.sql")
    ddl = "\n".join(line for line in script.read_text(encoding="utf-8").splitlines()
                    if not line.startswith("\\"))
    with psycopg.connect(autocommit=True) as db:
        if db.info.dbname != service + "_db":
            raise RuntimeError("Unexpected database")
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            os.environ["PGOPTIONS"] = "-c search_path=" + schema
            with psycopg.connect() as conn:
                assert conn.execute("SELECT current_schema()").fetchone()[0] == schema
                conn.execute(ddl)
                conn.execute(ddl)
            with patch("tracing.setup_tracing", return_value=trace.get_tracer("test")):
                suite = unittest.defaultTestLoader.loadTestsFromName("check_" + service)
                return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()
        finally:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


if __name__ == "__main__":
    sys.exit(0 if run(*sys.argv[1:]) else 1)
