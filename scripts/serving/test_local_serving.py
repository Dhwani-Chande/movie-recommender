#!/usr/bin/env python3
"""Start Gunicorn locally and test recommendation responses."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import urlopen


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=root / "models/model_a/model_a_20261024.json.gz")
    parser.add_argument("--output", type=Path, help="Optional JSON report file")
    args = parser.parse_args()
    # Release the ephemeral port before Gunicorn binds; any rare race fails safely.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, BIND=f"127.0.0.1:{port}", MODEL_PATH=str(args.model.resolve()))
    base = f"http://127.0.0.1:{port}"
    # A temporary log avoids filling the terminal with benchmark request logs.
    with tempfile.TemporaryFile(mode="w+t", dir=root) as logs:
        server = subprocess.Popen(
            [sys.executable, "-m", "gunicorn", "--config", "gunicorn.conf.py", "wsgi:app"],
            cwd=root, env=env, stdout=logs, stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 90
            while True:
                if server.poll() is not None:
                    raise RuntimeError("Gunicorn exited during startup")
                try:
                    with urlopen(base + "/health", timeout=1) as response:
                        if response.status == 200 and response.read() == b"ok\n":
                            break
                except (URLError, TimeoutError):
                    pass
                if time.monotonic() >= deadline:
                    raise RuntimeError("Gunicorn did not become healthy within 90 seconds")
                time.sleep(0.2)
            command = [sys.executable, "scripts/serving/check_service.py", "--base-url", base,
                       "--model", str(args.model.resolve()), "--requests", "500", "--concurrency", "8"]
            if args.output:
                command.extend(["--output", str(args.output.resolve())])
            subprocess.run(command, cwd=root, check=True)
        except Exception:
            logs.seek(0)
            print(logs.read(), file=sys.stderr)
            raise
        finally:
            server.terminate()
            try:
                server.wait(timeout=40)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    main()
