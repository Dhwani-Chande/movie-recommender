"""Deploy a Model A artifact to the running recommendation container without downtime.

The container reads MODEL_PATH=/models/current/model_a.json.gz from a mounted model root
(compose.yaml). Deploying a model:

1. verifies the artifact (SHA-256 against the candidate manifest, and the service's own loader);
2. copies it into <model-root>/releases/<release>/;
3. atomically repoints <model-root>/current at that release;
4. sends gunicorn HUP, which starts new workers on the new model before stopping the old ones;
5. polls the live service until every response carries the new X-Model-SHA256 header.

If the new model never shows up, `current` is pointed back at the previous release and the
service is reloaded again. Each deployment writes a JSON record with the hashes before and after.

    python -m scripts.serving.deploy data/candidates/data-20261123
    python -m scripts.serving.deploy --install-only models/model_a/model_a_20261024.json.gz   # first start
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.error import URLError
from urllib.request import urlopen

from service import load_model

ROOT = Path(__file__).resolve().parents[2]
MODEL_FILE = "model_a.json.gz"
DEFAULT_RELOAD = "docker compose kill -s HUP recommender"

# fetch(url) -> (status, headers, body)
Fetch = Callable[[str], tuple[int, dict, str]]


class DeployError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def resolve_candidate(candidate: Path) -> tuple[Path, str]:
    """Return the model file and its verified SHA-256."""
    if candidate.is_dir():
        model = candidate / MODEL_FILE
        if not model.is_file():
            raise DeployError(f"{candidate} has no {MODEL_FILE}")
        manifest_path = candidate / "manifest.json"
        expected = None
        if manifest_path.is_file():
            try:
                expected = json.loads(manifest_path.read_text(encoding="utf-8"))["model"]["sha256"]
            except (ValueError, KeyError, TypeError) as exc:
                raise DeployError(f"unreadable manifest {manifest_path}: {exc}") from exc
    elif candidate.is_file():
        model, expected = candidate, None
    else:
        raise DeployError(f"candidate not found: {candidate}")
    digest = sha256(model)
    if expected is not None and digest != expected:
        raise DeployError(f"{model} SHA-256 {digest} does not match manifest {expected}")
    try:
        _, loaded_digest = load_model(model)
    except (OSError, ValueError) as exc:
        raise DeployError(f"service cannot load {model}: {exc}") from exc
    assert loaded_digest == digest
    return model, digest


def install(model: Path, digest: str, model_root: Path, now: datetime) -> Path:
    """Copy the model (and any manifest/metrics beside it) into a new release directory."""
    release = model_root / "releases" / f"{now:%Y%m%dT%H%M%SZ}-{digest[:12]}"
    release.mkdir(parents=True)
    shutil.copy2(model, release / MODEL_FILE)
    for extra in ("manifest.json", "metrics.json"):
        if (model.parent / extra).is_file() and model.name == MODEL_FILE:
            shutil.copy2(model.parent / extra, release / extra)
    if sha256(release / MODEL_FILE) != digest:
        raise DeployError(f"copy of {model} into {release} is corrupt")
    return release


def current_release(model_root: Path) -> Path | None:
    link = model_root / "current"
    return (model_root / os.readlink(link)) if link.is_symlink() else None


def point_current(model_root: Path, release: Path) -> None:
    """Atomically switch `current` to the release (relative link, so it also resolves in the container)."""
    temporary = model_root / ".current.tmp"
    if temporary.is_symlink() or temporary.exists():
        temporary.unlink()
    temporary.symlink_to(release.relative_to(model_root))
    os.replace(temporary, model_root / "current")


def http_get(url: str, timeout: float = 2.0) -> tuple[int, dict, str]:
    try:
        with urlopen(url, timeout=timeout) as response:
            return response.status, dict(response.headers), response.read().decode("utf-8", "replace")
    except OSError as exc:
        # URLError, refused connections and read timeouts while workers restart: report and keep polling.
        status = getattr(exc, "code", 0) if isinstance(exc, URLError) else 0
        return status, dict(getattr(exc, "headers", None) or {}), str(exc)


def live_sha(fetch: Fetch, base_url: str) -> str | None:
    status, headers, _ = fetch(f"{base_url}/health")
    return headers.get("X-Model-SHA256") if status == 200 else None


def wait_for_sha(fetch: Fetch, base_url: str, digest: str, timeout: float, consecutive: int = 10,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> bool:
    """True once `consecutive` health checks in a row report the digest (so no old worker is left)."""
    deadline = clock() + timeout
    streak = 0
    while clock() < deadline:
        streak = streak + 1 if live_sha(fetch, base_url) == digest else 0
        if streak >= consecutive:
            return True
        sleep(0.2)
    return False


def run_reload(command: str) -> None:
    result = subprocess.run(shlex.split(command), cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        raise DeployError(f"reload command failed ({command}): {result.stderr.strip()}")


def deploy(candidate: Path, model_root: Path, base_url: str, reload: Callable[[], None], fetch: Fetch | None = None,
           timeout: float = 120.0, probe_user: str = "1", now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
           install_only: bool = False, **wait_options) -> dict:
    fetch = fetch or http_get
    model, digest = resolve_candidate(candidate)
    model_root.mkdir(parents=True, exist_ok=True)
    started = now()
    before = live_sha(fetch, base_url)
    previous = current_release(model_root)
    record = {
        "started_utc": started.isoformat(),
        "candidate": str(candidate),
        "sha256_before": before,
        "sha256_target": digest,
        "previous_release": previous.name if previous else None,
    }
    if before == digest and not install_only:
        record.update(status="unchanged", sha256_after=before)
        return record
    release = install(model, digest, model_root, started)
    record["release"] = release.name
    point_current(model_root, release)
    if install_only:
        record.update(status="installed", sha256_after=None, finished_utc=now().isoformat())
        return record
    reload()
    if not wait_for_sha(fetch, base_url, digest, timeout, **wait_options):
        if previous is not None:
            point_current(model_root, previous)
            reload()
        record.update(status="rolled_back", sha256_after=live_sha(fetch, base_url), finished_utc=now().isoformat())
        raise DeployError(json.dumps(record))
    status, headers, body = fetch(f"{base_url}/recommend/{probe_user}")
    record.update(
        status="deployed",
        sha256_after=live_sha(fetch, base_url),
        finished_utc=now().isoformat(),
        probe={"user": probe_user, "status": status, "sha256": headers.get("X-Model-SHA256"),
               "movies": len([movie for movie in body.split(",") if movie]) if status == 200 else 0},
    )
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("candidate", type=Path, help="Candidate directory from retrain.sh, or a model_a .json.gz file")
    parser.add_argument("--model-root", type=Path, default=Path(os.environ.get("MODEL_ROOT", ROOT / "deploy/models")))
    parser.add_argument("--url", default=os.environ.get("SERVICE_URL", "http://127.0.0.1:8082"))
    parser.add_argument("--reload-cmd", default=os.environ.get("RELOAD_CMD", DEFAULT_RELOAD),
                        help=f"Command that makes the service reload its model (default: {DEFAULT_RELOAD})")
    parser.add_argument("--timeout", type=float, default=120.0, help="Seconds to wait for the new model to go live")
    parser.add_argument("--install-only", action="store_true",
                        help="Install and point `current` at the model without reloading (first start of the container)")
    parser.add_argument("--record-dir", type=Path, default=ROOT / "results/deployments")
    args = parser.parse_args(argv)
    try:
        record = deploy(args.candidate, args.model_root.resolve(), args.url.rstrip("/"),
                        lambda: run_reload(args.reload_cmd), timeout=args.timeout,
                        install_only=args.install_only)
        code = 0
    except DeployError as exc:
        try:
            record = json.loads(str(exc))
        except ValueError:
            print(f"Deployment failed: {exc}", file=sys.stderr)
            return 1
        code = 1
    args.record_dir.mkdir(parents=True, exist_ok=True)
    out = args.record_dir / f"deploy_{record['started_utc'][:19].replace(':', '').replace('-', '')}Z.json"
    out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"{record['status']}: {record['sha256_before']} -> {record.get('sha256_after')} | record: {out}")
    return code


if __name__ == "__main__":
    sys.exit(main())
