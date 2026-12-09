"""Join a recommendation audit record to the immutable manifest that served it."""

import argparse
import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from scripts.m3.cohort import token_for


MARKER = "recommendation_audit "
LOGGER = logging.getLogger(__name__)


def read_manifest(path, expected_model):
    raw = path.read_bytes()
    try:
        manifest = json.loads(raw)
        if manifest["model"]["sha256"] != expected_model:
            raise ValueError("audit manifest model hash does not match the loaded model")
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise ValueError("invalid audit manifest") from error
    return manifest, hashlib.sha256(raw).hexdigest()


class RecommendationAudit:
    def __init__(self, key, model_path, model_sha256):
        if len(key) < 32:
            raise ValueError("M3_PROVENANCE_KEY must be at least 32 bytes")
        self.key = key
        self.model_sha256 = model_sha256
        manifest, self.manifest_id = read_manifest(model_path.with_name("manifest.json"), model_sha256)
        self.policy = manifest.get("ranking_policy", {}).get("name", "model_a")

    @classmethod
    def from_environment(cls, model_path, model_sha256):
        key = os.environ.get("M3_PROVENANCE_KEY")
        return cls(key.encode(), model_path, model_sha256) if key else None

    def record(self, user_id, response_body, ranking, experiment=None):
        request_id = uuid4().hex
        entry = {
            "request_id": request_id,
            "served_at_utc": datetime.now(timezone.utc).isoformat(),
            "user_token": token_for(self.key, user_id),
            "response_sha256": hashlib.sha256(response_body).hexdigest(),
            "ranking": ranking,
            "model_sha256": self.model_sha256,
            "manifest_sha256": self.manifest_id,
            "ranking_policy": self.policy,
        }
        if experiment is not None:
            entry["experiment"] = experiment
        LOGGER.info("%s%s", MARKER, json.dumps(entry, separators=(",", ":")))
        return request_id


def trace(log, request_id, manifest_path):
    found = None
    for line in log:
        _, marker, entry = line.partition(MARKER)
        if marker:
            row = json.loads(entry)
            if row.get("request_id") == request_id:
                if found is not None:
                    raise ValueError("duplicate recommendation ID in audit log")
                found = row
    if found is None:
        raise ValueError("recommendation ID was not found")
    manifest, digest = read_manifest(manifest_path, found["model_sha256"])
    if digest != found["manifest_sha256"]:
        raise ValueError("manifest hash does not match the recommendation audit record")
    fields = ("request_id", "served_at_utc", "response_sha256", "ranking", "model_sha256",
              "manifest_sha256", "ranking_policy", "experiment")
    return {
        "recommendation": {field: found[field] for field in fields if field in found},
        "pipeline": manifest.get("pipeline"),
        "snapshot_id": manifest.get("snapshot_id"),
        "inputs": manifest["inputs"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path, help="Restricted service log containing recommendation audit records")
    parser.add_argument("request_id", help="X-Recommendation-ID from the response")
    parser.add_argument("manifest", type=Path, help="Manifest from the release that served the response")
    args = parser.parse_args()
    try:
        with args.log.open(encoding="utf-8") as lines:
            print(json.dumps(trace(lines, args.request_id, args.manifest), indent=2))
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Trace failed: {error}\n")


if __name__ == "__main__":
    main()
