"""Run PostgreSQL and GraphQL checks with one result line per suite."""
import argparse
import re
import subprocess
import sys
import tempfile

from check_postgres import ROOT, SERVICES


def commands(local):
    for db in SERVICES:
        cmd = [sys.executable, "tests/check_postgres.py", "--service", db]
        yield db + "_db", cmd + (["--local"] if local else [])
    if local:
        yield "GraphQL", [sys.executable, "tests/check_graphql.py"]
    else:
        yield "GraphQL", [
            "docker", "compose", "run", "--rm", "-T", "--no-deps",
            "-v", "./tests:/checks:ro", "graphql", "python", "/checks/check_graphql.py",
        ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="use local Python and PostgreSQL")
    args = parser.parse_args()
    passed = tests = total = 0
    with tempfile.NamedTemporaryFile(prefix="market-tests-", suffix=".log", delete=False) as log:
        print("PostgreSQL + GraphQL     Tests   Result", flush=True)
        for name, cmd in commands(args.local):
            total += 1
            try:
                run = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                output, code = run.stdout, run.returncode
            except OSError as exc:
                output, code = str(exc).encode(), 1
            log.write(f"\n--- {name} (exit {code}) ---\n".encode() + output)
            log.flush()
            match = re.search(rb"(?m)^Ran (\d+) tests? in ", output)
            count = int(match[1]) if match else 0
            tests += count
            ok = code == 0 and count > 0 and re.search(rb"(?m)^OK\r?$", output)
            passed += int(bool(ok))
            print(f"{name:<24} {count:>5}   {'PASS' if ok else 'FAIL'}", flush=True)
    print(f"Suites passed: {passed}/{total}  |  Tests run: {tests}")
    print("Log:", log.name)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
