"""Build a release candidate from one supplied snapshot of train/test watches."""

import argparse
import csv
import gzip
import hashlib
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from service import load_model
from scripts.model_a.data import load_watch_history
from scripts.model_a.evaluate import evaluate_model
from scripts.model_a.save import save_model
from scripts.model_a.train import train_model


ROOT = Path(__file__).resolve().parents[2]
PIPELINE_FILES = (
    "requirements.txt",
    "retrain.sh",
    "scripts/model_a/data.py",
    "scripts/model_a/evaluate.py",
    "scripts/model_a/experiment.py",
    "scripts/model_a/retrain.py",
    "scripts/model_a/save.py",
    "scripts/model_a/train.py",
    "service.py",
)


def pipeline_version():
    """Identify the actual pipeline bytes and record Git HEAD when they are committed."""
    files = {name: sha256(ROOT / name) for name in PIPELINE_FILES}
    version = {
        "git_commit": None,
        "code_sha256": hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest(),
        "files": files,
    }
    try:
        commands = (
            ("rev-parse", "HEAD"),
            ("status", "--porcelain", "--untracked-files=all", "--", *PIPELINE_FILES),
            ("ls-files", "--", *PIPELINE_FILES),
        )
        head, status, tracked = [
            subprocess.check_output(["git", "-C", str(ROOT), *args], text=True, stderr=subprocess.DEVNULL).strip()
            for args in commands
        ]
    except (OSError, subprocess.CalledProcessError):
        return version
    if not status and set(tracked.splitlines()) == set(PIPELINE_FILES):
        version["git_commit"] = head
    return version


def sha256(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def describe_split(path):
    """Record input identity and the latest first watch if timestamps are supplied."""
    digest = sha256(path)
    opener = gzip.open if path.suffix == ".gz" else open
    latest = None
    with opener(path, "rt", encoding="utf-8", newline="") as handle:
        rows = csv.DictReader(handle)
        if "first_ts" in (rows.fieldnames or ()):
            for row in rows:
                if row.get("event_type", "watch") == "watch":
                    try:
                        stamp = datetime.fromisoformat(row["first_ts"] or "")
                    except ValueError as exc:
                        raise ValueError(f"{path}:{rows.line_num}: invalid first_ts") from exc
                    stamp = stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
                    if latest is None or stamp > latest:
                        latest = stamp
    return {
        "file": path.name,
        "sha256": digest,
        "latest_first_watch_utc": latest.isoformat() if latest else None,
    }


def build_candidate(train_path, test_path, destination, snapshot_id=None, require_committed=False):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Choose a new candidate directory: {destination}")
    if train_path.samefile(test_path):
        raise ValueError("Supply separate training and test splits.")
    pipeline = pipeline_version()
    if require_committed and not pipeline["git_commit"]:
        raise ValueError("Commit the training pipeline files before building a production candidate.")
    inputs = {"train": describe_split(train_path), "test": describe_split(test_path)}
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".retrain-") as work:
        candidate = Path(work) / "candidate"
        candidate.mkdir()
        model_path = candidate / "model_a.json.gz"
        history = load_watch_history(train_path)
        fallback, ranked_users = train_model(history)
        save_model(model_path, fallback, ranked_users)
        model, digest = load_model(model_path)
        metrics = evaluate_model(model, history, load_watch_history(test_path))
        for name, path in (("train", train_path), ("test", test_path)):
            if sha256(path) != inputs[name]["sha256"]:
                raise ValueError(f"{name} split changed during retraining")
        if pipeline_version() != pipeline:
            raise ValueError("training pipeline source changed during retraining")
        manifest = {
            "completed_at_utc": datetime.now(timezone.utc).isoformat(),
            "pipeline": pipeline,
            "snapshot_id": snapshot_id,
            "inputs": inputs,
            "model": {"file": model_path.name, "bytes": model_path.stat().st_size, "sha256": digest},
            "metrics_file": "metrics.json",
        }
        for name, values in (("metrics", metrics), ("manifest", manifest)):
            (candidate / f"{name}.json").write_text(json.dumps(values, indent=2) + "\n", encoding="utf-8")
        candidate.rename(destination)
    print(f"Candidate: {destination} | SHA256: {digest} | Macro Recall@20: {metrics['macro_recall_at_20']:.6f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("train", type=Path, help="Training watches CSV or CSV.GZ")
    parser.add_argument("test", type=Path, help="Held-out watches from the same snapshot")
    parser.add_argument("destination", type=Path, help="New directory for model_a.json.gz, metrics.json and manifest.json")
    parser.add_argument("--snapshot-id", help="Name of the release or source snapshot")
    parser.add_argument("--require-committed", action="store_true", help="Require a committed training pipeline")
    args = parser.parse_args()
    try:
        build_candidate(args.train, args.test, args.destination, args.snapshot_id, args.require_committed)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Retraining failed: {exc}\n")


if __name__ == "__main__":
    main()
