"""Warm a Model A release in the standby slot and switch the M3 proxy."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import ProxyHandler, build_opener

from scripts.data.ids import is_valid_movie_id, is_valid_user_id

REPO = Path(__file__).resolve().parents[2]
MODEL = "model_a.json.gz"
OTHER_SLOT = {"blue": "green", "green": "blue"}
# The probe addresses are local. Ignore proxy settings inherited from the host.
HTTP = build_opener(ProxyHandler({}))


class RolloutError(RuntimeError):
    pass


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest_file(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def read_manifest(raw: bytes) -> str:
    try:
        model = json.loads(raw)["model"]
        digest = model["sha256"]
        if model["file"] == MODEL and re.fullmatch(r"[a-f0-9]{64}", digest):
            return digest
    except (ValueError, KeyError, TypeError):
        pass
    raise RolloutError(f"Manifest must identify {MODEL} with its full SHA-256.")


def installed_digest(release: Path) -> str:
    expected = read_manifest((release / "manifest.json").read_bytes())
    if digest_file(release / MODEL) != expected:
        raise RolloutError("Installed release model no longer matches its manifest.")
    return expected


def serving_directory(path: Path) -> None:
    """Allow the non-root container to traverse its mount while keeping the host root private."""
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o755)


def stage(root: Path, candidate: Path) -> tuple[Path, str]:
    manifest = (candidate / "manifest.json").read_bytes()
    digest = read_manifest(manifest)
    releases = root / "releases"
    serving_directory(root)
    serving_directory(releases)
    release = releases / f"{digest[:16]}-{hashlib.sha256(manifest).hexdigest()[:16]}"
    if release.exists():
        if (release / "manifest.json").read_bytes() != manifest or installed_digest(release) != digest:
            raise RolloutError("Existing release differs from the requested candidate.")
        if digest_file(candidate / MODEL) != digest:
            raise RolloutError("Candidate model does not match the manifest.")
        return release, digest

    with TemporaryDirectory(dir=releases, prefix=".stage-") as tmp:
        staged = Path(tmp) / "release"
        staged.mkdir(mode=0o755)
        shutil.copyfile(candidate / MODEL, staged / MODEL)
        (staged / "manifest.json").write_bytes(manifest)
        if (candidate / "metrics.json").is_file():
            shutil.copyfile(candidate / "metrics.json", staged / "metrics.json")
        if installed_digest(staged) != digest:
            raise RolloutError("Copied candidate does not match the manifest.")
        for path in staged.iterdir():
            path.chmod(0o444)
        staged.rename(release)
        release.chmod(0o555)
    return release, digest


def set_slot(root: Path, slot: str, release: Path) -> None:
    slots = root / "slots"
    serving_directory(slots)
    with TemporaryDirectory(dir=slots, prefix=".slot-") as tmp:
        link = Path(tmp) / "link"
        link.symlink_to(Path("..", "releases", release.name))
        link.replace(slots / slot)


def proxy_config(slot: str) -> str:
    if slot not in OTHER_SLOT:
        raise RolloutError(f"Invalid slot {slot!r}.")
    return f"""# active-slot: {slot}
pid /var/run/nginx.pid;
worker_processes 1;
worker_shutdown_timeout 5s;
error_log /dev/stderr warn;
events {{ worker_connections 1024; }}
http {{
    access_log off;
    keepalive_timeout 0;
    server {{
        listen 8082;
        location / {{
            proxy_pass http://{slot}:8082;
            proxy_http_version 1.1;
            proxy_set_header Connection close;
            proxy_connect_timeout 150ms;
            proxy_send_timeout 200ms;
            proxy_read_timeout 600ms;
            proxy_hide_header X-M3-Slot;
            add_header X-M3-Slot {slot} always;
        }}
    }}
}}
"""


def probe(url: str, digest: str, slot: str | None, budget: float) -> dict:
    started = time.monotonic()
    record = {"observed_at_utc": now_utc(), "ok": False}
    try:
        with HTTP.open(url, timeout=budget) as response:
            titles = response.read(16385).decode("utf-8")
            movies = titles.removesuffix("\n").split(",")
            spent = time.monotonic() - started
            record.update(
                status=response.status, sha256=response.headers.get("X-Model-SHA256"),
                slot=response.headers.get("X-M3-Slot"), movies=len(movies),
                latency_ms=round(spent * 1_000, 3),
            )
            record["ok"] = (
                response.status == 200 and response.geturl() == url
                and record["sha256"] == digest and (slot is None or record["slot"] == slot)
                and len(titles) <= 16384 and 1 <= len(movies) <= 20
                and len(movies) == len(set(movies)) and all(map(is_valid_movie_id, movies))
                and spent < budget
            )
    except (OSError, UnicodeError, ValueError) as exc:
        record["error"] = type(exc).__name__
    return record


class Runtime:
    def __init__(self, root: Path, project: str, user: str, timeout: float):
        self.root = root
        self.models = root / "models"
        self.proxy = root / "proxy"
        self.config = self.proxy / "active.conf"
        self.timeout = timeout
        self.user = user
        self.command = ["docker", "compose", "-p", project, "-f", str(REPO / "compose.m3.yaml")]
        self.env = {**os.environ, "M3_ROOT": str(root)}
        self.ports = {
            slot: int(os.environ.get(name, default))
            for slot, name, default in (
                ("proxy", "M3_PROXY_PORT", "18082"),
                ("blue", "M3_BLUE_PORT", "18083"),
                ("green", "M3_GREEN_PORT", "18084"),
            )
        }
        if len(set(self.ports.values())) != 3 or not all(1 <= n <= 65535 for n in self.ports.values()):
            raise RolloutError("Proxy and slot probe ports must be three distinct TCP port numbers.")
        # Explicitly mirror the ports used by the CLI into Compose, even if .env sets other defaults.
        for slot, port in self.ports.items():
            self.env[f"M3_{slot.upper()}_PORT"] = str(port)

    def compose(self, *args: str) -> None:
        subprocess.run([*self.command, *args], cwd=REPO, env=self.env,
                       timeout=max(120, self.timeout), check=True, stdout=sys.stderr)

    def active(self) -> str | None:
        if not self.config.is_file():
            return None
        match = re.fullmatch(r"# active-slot: (blue|green)", self.config.read_text().partition("\n")[0])
        if not match:
            raise RolloutError("The active proxy configuration is unrecognized.")
        return match[1]

    def verify_bootstrap(self) -> None:
        result = subprocess.run(
            [*self.command, "ps", "-q", "proxy"], cwd=REPO, env=self.env,
            timeout=30, check=True, stdout=subprocess.PIPE, text=True,
        )
        if result.stdout.strip():
            raise RolloutError("This Compose project already has a running proxy. Use its rollout root.")

    def slot_digest(self, slot: str) -> str:
        return installed_digest(self.models / "slots" / slot)

    def await_slot(self, port: str, digest: str, reported_slot: str | None, checks: int) -> dict:
        url = f"http://127.0.0.1:{self.ports[port]}/recommend/{self.user}"
        expires = time.monotonic() + self.timeout
        consecutive = 0
        latest: dict = {}
        while time.monotonic() < expires:
            latest = probe(url, digest, reported_slot, .8)
            consecutive = consecutive + 1 if latest["ok"] else 0
            if consecutive == checks:
                return {**latest, "consecutive": checks}
            time.sleep(.2)
        raise RolloutError(f"Timed out waiting for {port} readiness: {latest}")

    def route(self, slot: str, bootstrap: bool) -> None:
        self.proxy.mkdir(parents=True, exist_ok=True)
        staged = self.proxy / "staged.conf"
        staged.write_text(proxy_config(slot), encoding="utf8")
        if not bootstrap:
            # Validate against the proxy container's DNS and configuration before replacing the route.
            self.compose("exec", "-T", "proxy", "nginx", "-t", "-c", "/m3-proxy/staged.conf")
        staged.replace(self.config)
        if bootstrap:
            self.compose("up", "-d", "--no-deps", "proxy")
        else:
            self.compose("exec", "-T", "proxy", "nginx", "-s", "reload", "-c", "/m3-proxy/active.conf")


def perform(runtime: Runtime, action: str, candidate: Path | None, record: dict) -> None:
    active = runtime.active()
    if not active and action == "rollback":
        raise RolloutError("There is no active release to roll back.")
    if not active:
        runtime.verify_bootstrap()
    standby = OTHER_SLOT[active] if active else "blue"
    before = runtime.slot_digest(active) if active else None
    record.update(slot_before=active, sha256_before=before, slot_target=standby)
    if active and action == "deploy":
        record["before_probe"] = runtime.await_slot("proxy", before, active, 1)
    if action == "deploy":
        release, digest = stage(runtime.models, candidate)
        if digest == before:
            raise RolloutError("This model SHA-256 is already active.")
        record["release"] = release.name
        set_slot(runtime.models, standby, release)
        runtime.compose("up", "-d", "--build", "--no-deps", "--force-recreate", standby)
    else:
        digest = runtime.slot_digest(standby)
    record["sha256_target"] = digest
    record["standby_probe"] = runtime.await_slot(standby, digest, None, 5)
    record["switch_started_at_utc"] = now_utc()
    try:
        runtime.route(standby, bootstrap=active is None)
        record["after_probe"] = runtime.await_slot("proxy", digest, standby, 5)
    except (RolloutError, OSError, subprocess.SubprocessError) as exc:
        if active:
            try:
                runtime.route(active, bootstrap=False)
                record["rollback_probe"] = runtime.await_slot("proxy", before, active, 5)
            except (RolloutError, OSError, subprocess.SubprocessError) as restore_exc:
                record.update(status="rollback_unverified", rollback_error=str(restore_exc))
            else:
                record.update(status="restored_previous", slot_after=active, sha256_after=before)
        else:
            runtime.config.unlink(missing_ok=True)
            try:
                runtime.compose("stop", "proxy")
            except (OSError, subprocess.SubprocessError) as stop_error:
                record.update(status="bootstrap_cleanup_unverified", cleanup_error=str(stop_error))
        raise RolloutError(f"Could not verify proxy on {standby}: {exc}") from exc
    status = {"rollback": "rolled_back", "deploy": "deployed"}[action]
    record.update(status=status, slot_after=standby, sha256_after=digest)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(os.environ.get("M3_ROOT", REPO / "deploy/m3")))
    parser.add_argument("--project", default=os.environ.get("M3_PROJECT", "team04-m3"))
    parser.add_argument("--probe-user", default="1")
    parser.add_argument("--timeout", type=float, default=120)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("deploy").add_argument("candidate", type=Path)
    commands.add_parser("rollback")
    args = parser.parse_args(argv)
    if not is_valid_user_id(args.probe_user) or not 0 < args.timeout <= 600:
        parser.error("Use a valid probe user ID and a timeout between 0 and 600 seconds.")

    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc)
    record = {"action": args.action, "started_at_utc": started.isoformat(), "status": "failed"}
    code = 0
    with (root / ".rollout.lock").open("a", encoding="utf8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another rollout is running for this stack.", file=sys.stderr)
            return 1
        try:
            runtime = Runtime(root, args.project, args.probe_user, args.timeout)
            perform(runtime, args.action, getattr(args, "candidate", None), record)
        except (RolloutError, OSError, subprocess.SubprocessError, ValueError) as exc:
            record["error"] = str(exc)
            code = 1
        record["finished_at_utc"] = now_utc()
        records = root / "records"
        records.mkdir(exist_ok=True)
        out = records / f"{started:%Y%m%dT%H%M%S%fZ}.json"
        out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf8")
        print(out)
    return code


if __name__ == "__main__":
    sys.exit(main())
