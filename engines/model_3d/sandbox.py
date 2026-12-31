"""Only stdin and stdout cross the disposable process boundary."""

import json
import subprocess
import sys
from pathlib import Path


class Unavailable(RuntimeError):
    pass


def generate(source):
    if not isinstance(source, str) or not 0 < len(source.encode()) <= 16384:
        raise ValueError("Expected a nonempty program under 16 KiB")
    if sys.platform != "darwin":
        raise Unavailable("The isolated geometry worker requires macOS.")
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                "-B",
                str(Path(__file__).with_name("geometry_worker.py").resolve()),
            ],
            input=source.encode(),
            env={},
            cwd="/",
            timeout=5,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    except subprocess.TimeoutExpired as e:
        raise ValueError("Geometry program timed out") from e
    except OSError as e:
        raise Unavailable("Cannot start geometry worker") from e
    if result.returncode == 65:
        raise ValueError(
            "Invalid program. Use numeric assignments, range(n) and part with named fields only."
        )
    if result.returncode or not result.stdout or len(result.stdout) > 65537:
        raise Unavailable(
            "Mac isolation unavailable or worker stopped. No unisolated fallback."
        )
    return json.loads(result.stdout)


def check():
    if generate("part(op='bead',material='gold')") != [
        dict(op="bead", material="gold")
    ]:
        raise Unavailable("Sandbox self-test failed")


def studio(source):
    """The parent caps wall time, resident memory and pipe output independently."""
    import os
    import selectors
    import tempfile
    import time

    if sys.platform != "darwin":
        raise Unavailable("Studio Python requires macOS.")
    if not isinstance(source, str) or not 0 < len(source.encode()) <= 16384:
        raise ValueError("Expected a program under 16 KiB")
    with tempfile.TemporaryDirectory(prefix="voxora-design-") as tmp:
        env = dict(HOME=tmp, TMPDIR=tmp, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
        cmd = [
            sys.executable,
            "-I",
            "-B",
            str(Path(__file__).with_name("studio_worker.py").resolve()),
        ]
        with subprocess.Popen(
            cmd,
            env=env,
            cwd=tmp,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        ) as proc:
            try:
                deadline = time.monotonic() + 35
                buf = bytearray()
                pending = source.encode()
                with selectors.DefaultSelector() as sel:
                    sel.register(proc.stdin, selectors.EVENT_WRITE)
                    sel.register(proc.stdout, selectors.EVENT_READ)
                    os.set_blocking(proc.stdin.fileno(), False)
                    last = 0
                    while proc.poll() is None or sel.get_map():
                        now = time.monotonic()
                        if now > deadline:
                            raise ValueError("Worker timed out")
                        if now - last > 0.2 and proc.poll() is None:
                            rss = subprocess.run(
                                ["/bin/ps", "-o", "rss=", "-p", str(proc.pid)],
                                capture_output=True,
                                timeout=2,
                            ).stdout.strip()
                            if rss and int(rss) > 1200 * 1024:
                                raise ValueError("Memory budget exceeded")
                            last = now
                        for key, _ in sel.select(0.08):
                            if key.fileobj is proc.stdin:
                                try:
                                    pending = pending[
                                        os.write(proc.stdin.fileno(), pending) :
                                    ]
                                except BrokenPipeError:
                                    pending = b""
                                if not pending:
                                    sel.unregister(proc.stdin)
                                    proc.stdin.close()
                            else:
                                chunk = os.read(proc.stdout.fileno(), 65536)
                                if not chunk:
                                    sel.unregister(proc.stdout)
                                buf.extend(chunk)
                                if len(buf) > 3000000:
                                    raise ValueError("Mesh output limit")
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
        if proc.returncode == 65:
            import re

            if re.fullmatch(rb'\["[A-Za-z]{1,40}", [0-9]{1,6}\]', buf):
                kind, line = json.loads(buf)
                raise ValueError(
                    f"{kind} at script line {line}. Repair using the supplied API."
                )
            raise ValueError("Script failed. Use the supplied part and mesh API.")
        if proc.returncode:
            raise Unavailable("Isolated Blender worker unavailable. No fallback.")
        try:
            rows = json.loads(buf)
        except (ValueError, RecursionError) as exc:
            raise ValueError("Invalid output") from exc
        if not isinstance(rows, list) or len(rows) > 60:
            raise ValueError("Too many shapes")
        return rows
