"""Build a release candidate from one supplied snapshot of train/test watches."""

import argparse
import csv
import gzip
import hashlib
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from service import load_model
from scripts.model_a.data import load_watch_history
from scripts.model_a.evaluate import evaluate_model
from scripts.model_a.save import save_model
from scripts.model_a.train import train_model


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


def build_candidate(train_path, test_path, destination):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Choose a new candidate directory: {destination}")
    if train_path.samefile(test_path):
        raise ValueError("Supply separate training and test splits.")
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
        manifest = {
            "completed_at_utc": datetime.now(timezone.utc).isoformat(),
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
    args = parser.parse_args()
    try:
        build_candidate(args.train, args.test, args.destination)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Retraining failed: {exc}\n")


if __name__ == "__main__":
    main()
