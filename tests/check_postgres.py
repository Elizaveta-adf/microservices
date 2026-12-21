"""Run each database test in the service's own Python environment."""
import argparse
from pathlib import Path
import os
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
SERVICES = {"auth": "auth", "catalog": "catalog-1", "orders": "orders",
            "payment": "payment", "notification": "notification", "analytics": "analytics"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", action="store_true", help="use local libpq and Python")
    parser.add_argument("--service", choices=SERVICES)
    args = parser.parse_args()
    for db, service in SERVICES.items():
        if args.service and args.service != db:
            continue
        print(f"Testing {db}_db", flush=True)
        if args.local:
            folder = ("order" if db == "orders" else db) + "_service"
            subprocess.run(
                [sys.executable, ROOT / "tests/db/run.py", db, ROOT / "database/init"],
                cwd=ROOT / folder, env=dict(os.environ, PGDATABASE=f"{db}_db"), check=True,
            )
        else:
            subprocess.run([
                "docker", "compose", "run", "--rm", "-T", "--no-deps",
                "-v", "./tests/db:/checks:ro", "-v", "./database/init:/sql:ro",
                service, "python", "/checks/run.py", db, "/sql",
            ], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
