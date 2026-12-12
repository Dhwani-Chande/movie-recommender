"""Load a private, model-pinned cold-start cohort in each serving worker."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re

from scripts.cold_start.llm import GENRES


def token_for(key: bytes, user_id: str) -> str:
    return hmac.digest(key, user_id.encode(), "sha256").hex()


def arm_for(key: bytes, study: str, user_token: str) -> str:
    bucket = hmac.digest(key, f"cold-start/{study}/{user_token}".encode(), "sha256")[0]
    return "control" if bucket < 128 else "treatment"


class Cohort:
    def __init__(self, path: Path, key: bytes):
        raw = path.read_bytes()
        data = json.loads(raw)
        self.study = data["study"]
        self.key = key
        self.model_sha256 = data["model_sha256"]
        self.start = datetime.fromisoformat(data["start_utc"])
        self.end = datetime.fromisoformat(data["end_utc"])
        self.genres = data["users"]
        self.digest = hashlib.sha256(raw).hexdigest()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", self.study):
            raise ValueError("Invalid experiment ID")
        if not re.fullmatch(r"[a-f0-9]{64}", self.model_sha256):
            raise ValueError("The experiment requires a pinned model SHA-256")
        if not self.start.utcoffset() == self.end.utcoffset() == timezone.utc.utcoffset(None):
            raise ValueError("Experiment times must specify UTC")
        if self.start >= self.end:
            raise ValueError("Experiment start must precede its end")
        for token, genres in self.genres.items():
            if not re.fullmatch(r"[a-f0-9]{64}", token) or not isinstance(genres, list):
                raise ValueError("Invalid experiment participant")
            if len(genres) > 3 or any(genre not in GENRES for genre in genres):
                raise ValueError("Invalid experiment genres")

    @classmethod
    def from_environment(cls, audit, model_sha256):
        path = os.environ.get("M3_EXPERIMENT_FILE")
        if not path:
            return None
        if audit is None:
            raise ValueError("M3_EXPERIMENT_FILE requires the recommendation audit")
        cohort = cls(Path(path), audit.key)
        if cohort.model_sha256 != model_sha256:
            # The standby must still be able to warm a different release.
            return None
        return cohort

    def select(self, user_id, now):
        if not self.start <= now < self.end:
            return None
        token = token_for(self.key, user_id)
        if token not in self.genres:
            return None
        return arm_for(self.key, self.study, token), self.genres[token]
