"""Voxora local supervisor: starts embedded PostgreSQL, Core Gateway, Web UI, and Planner."""
from __future__ import annotations

import fcntl
import os
import signal
import socket
import subprocess as sp
import sys
import time
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent
DATA = ROOT / ".local"


def database_ready() -> bool:
    try:
        with psycopg.connect(host=str(DATA), port=55432, user="voxora", dbname="postgres", connect_timeout=2) as db:
            actual = db.execute("SHOW data_directory").fetchone()[0]
            if os.path.realpath(actual) != str((DATA / "postgres").resolve()):
                raise RuntimeError("The database socket belongs to another cluster.")
        return True
    except psycopg.OperationalError:
        return False


def main() -> None:
    os.chdir(ROOT)
    os.umask(0o077)
    DATA.mkdir(mode=0o700, exist_ok=True)
    DATA.chmod(0o700)
    guard = (DATA / "launcher.lock").open("a")
    try:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("Voxora already has a launcher running. Use its terminal to stop it.")

    for port in (8000, 5173):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                sys.exit(f"Port {port} is already in use. Stop that server before starting Voxora.")

    with socket.socket() as probe:
        planner_running = probe.connect_ex(("127.0.0.1", 5186)) == 0

    pg_bin = ROOT / "web/node_modules/@embedded-postgres/darwin-arm64/native/bin"
    cluster = DATA / "postgres"
    children: list[sp.Popen] = []
    db_child: sp.Popen | None = None
    stopping = False

    def stop(*_args) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    try:
        if not (cluster / "PG_VERSION").exists():
            sp.run(
                [pg_bin / "initdb", "-D", cluster, "-U", "voxora", "--auth-local=trust", "--auth-host=reject", "--encoding=UTF8", "--locale=C"],
                check=True,
            )
        if stopping:
            return
        if database_ready():
            print("Reusing existing local PostgreSQL cluster.", flush=True)
        else:
            db_child = sp.Popen([pg_bin / "postgres", "-D", cluster, "-k", DATA, "-p", "55432", "-h", ""], start_new_session=True)
            deadline = time.monotonic() + 30
            while not stopping:
                if db_child.poll() is not None:
                    raise RuntimeError("PostgreSQL failed to start.")
                if database_ready():
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError("PostgreSQL startup timed out.")
                time.sleep(0.15)
        if stopping:
            return

        children.append(sp.Popen([sys.executable, "-m", "uvicorn", "gateway.main:app", "--host", "127.0.0.1", "--port", "8000"], start_new_session=True))
        children.append(sp.Popen(["npm", "run", "dev"], cwd=ROOT / "web", start_new_session=True))
        if not planner_running and (DATA / "planner/server.py").exists():
            children.append(sp.Popen([sys.executable, "server.py"], cwd=DATA / "planner", start_new_session=True))

        print("Voxora running -> Web: http://127.0.0.1:5173 | Gateway: http://127.0.0.1:8000/api/health", flush=True)
        while not stopping:
            if any(c.poll() is not None for c in children):
                raise RuntimeError("A Voxora service exited unexpectedly.")
            if db_child is not None and db_child.poll() is not None:
                raise RuntimeError("PostgreSQL exited.")
            time.sleep(0.25)
    finally:
        print("Stopping Voxora...", flush=True)
        for c in children:
            if c.poll() is None:
                try:
                    os.killpg(c.pid, signal.SIGINT)
                except ProcessLookupError:
                    pass
        for c in children:
            c.wait()
        if db_child is not None:
            if db_child.poll() is None:
                db_child.send_signal(signal.SIGINT)
            db_child.wait()
        guard.close()
        print("Voxora stopped.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, sp.CalledProcessError) as exc:
        sys.exit(str(exc))
