"""Build a release that replaces the last warm-user slot with an unseen title."""

import argparse
import hashlib
import json
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from scripts.m3.provenance import read_manifest
from scripts.model_a.data import load_watch_history, valid_movie_id
from scripts.model_a.evaluate import evaluate_model
from scripts.model_a.retrain import sha256
from scripts.model_a.save import LIMIT, save_model
from service import load_model


def discover(ranking, watched, pool, head=None):
    """Keep the first 19 positions. Replace the last slot when a candidate exists."""
    if len(ranking) != LIMIT or (head is not None and ranking[-1] not in head):
        return ranking
    shown = set(ranking)
    choice = next((movie for movie in pool if movie not in watched and movie not in shown), None)
    return [*ranking[:-1], choice] if choice is not None else ranking


def build_release(baseline, train, test, reference, destination):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Choose a new output directory: {destination}")
    model_path = baseline / "model_a.json.gz"
    model, base_hash = load_model(model_path)
    manifest, base_manifest_hash = read_manifest(baseline / "manifest.json", base_hash)
    train_hash, test_hash = sha256(train), sha256(test)
    if (train_hash, test_hash) != (manifest["inputs"]["train"]["sha256"], manifest["inputs"]["test"]["sha256"]):
        raise ValueError("watch split checksums must match the baseline manifest")
    if model["limit"] != LIMIT:
        raise ValueError("discovery slot requires a top-20 Model A release")
    reference_bytes = reference.read_bytes()
    head = set(json.loads(reference_bytes)["reference"]["movie_ids"])
    if len(head) != LIMIT or not all(valid_movie_id(movie) for movie in head):
        raise ValueError("reference must record 20 valid popularity-head IDs")
    history = load_watch_history(train)
    if model["recommendations"].keys() != history.keys():
        raise ValueError("baseline lists must cover the supplied training users")
    counts = Counter(movie for watched in history.values() for movie in watched if movie not in head)
    pool = sorted(counts, key=lambda movie: (-counts[movie], movie))[:100]
    changed = head_slots_before = total_slots = 0

    def rankings():
        nonlocal changed, head_slots_before, total_slots
        for user, original in model["recommendations"].items():
            updated = discover(original, history[user], pool, head)
            changed += updated is not original
            total_slots += len(original)
            head_slots_before += sum(movie in head for movie in original)
            yield user, updated

    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".discovery-", dir=destination.parent) as work:
        staged = Path(work) / "candidate"
        staged.mkdir()
        artifact = staged / model_path.name
        save_model(artifact, model["popular_movies"], rankings())
        cutoff = manifest.get("snapshot_id")
        manifest["completed_at_utc"] = datetime.now(timezone.utc).isoformat()
        manifest["ranking_policy"] = {
            "name": "warm_discovery_v1",
            "base_model_sha256": base_hash,
            "base_manifest_sha256": base_manifest_hash,
            "reference_sha256": hashlib.sha256(reference_bytes).hexdigest(),
            "policy_sha256": sha256(Path(__file__)),
            "warm_lists_changed": changed,
        }
        # Reuse the loaded rankings for the same-holdout comparison and release them
        # before reading the variant back into memory.
        held_out = load_watch_history(test)
        before = evaluate_model(model, history, held_out)
        del model
        variant, digest = load_model(artifact)
        after = evaluate_model(variant, history, held_out)
        manifest["model"] = {"file": artifact.name, "sha256": digest, "bytes": artifact.stat().st_size}
        metrics = {
            "snapshot_id": cutoff,
            "baseline": before,
            "discovery": after,
            "warm_catalog_slots": {
                "total": total_slots, "head_before": head_slots_before, "head_after": head_slots_before - changed,
                "fraction_before": head_slots_before / total_slots,
                "fraction_after": (head_slots_before - changed) / total_slots,
            },
        }
        for name, data in (("manifest", manifest), ("metrics", metrics)):
            (staged / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n")
        staged.rename(destination)
    return manifest["ranking_policy"], metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline", "train", "test", "reference", "destination"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        policy, metrics = build_release(args.baseline, args.train, args.test, args.reference, args.destination)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"Discovery candidate failed: {exc}\n")
    print(json.dumps({"ranking_policy": policy, "evaluation": metrics}, indent=2))


if __name__ == "__main__":
    main()
