from __future__ import annotations

import argparse
import csv
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Callable, Iterable

from scripts.data.api_client import ApiError, MetadataClient
from scripts.data.ids import is_valid_user_id
from scripts.data.schema import SchemaError, UserProfile
from scripts.online_eval.evaluate import read_requests

UNKNOWN_OCCUPATIONS = {"", "other", "other or not specified", "unknown"}


def describe(profile: UserProfile) -> str:
    occupation = profile.occupation.strip()
    if occupation.lower() in UNKNOWN_OCCUPATIONS:
        return f"I am {profile.age} years old."
    return f"I am {profile.age} years old and work as {occupation}."


def recent_unknown_users(rows: Iterable[tuple[datetime, str, str, str]], known: set[str] | dict,
                         since: datetime | None) -> list[str]:
    last_seen: dict[str, datetime] = {}
    for ts, user_id, _status, _results in rows:
        if since is not None and ts < since:
            continue
        if not is_valid_user_id(user_id) or user_id in known:
            continue
        if user_id not in last_seen or ts > last_seen[user_id]:
            last_seen[user_id] = ts
    return sorted(last_seen, key=lambda user: (last_seen[user], user), reverse=True)


def build_rows(users: Iterable[str], get_user: Callable[[str], UserProfile | None],
               limit: int) -> tuple[list[tuple[str, str]], Counter]:
    rows: list[tuple[str, str]] = []
    stats: Counter = Counter()
    for user_id in users:
        if len(rows) >= limit:
            break
        try:
            profile = get_user(user_id)
        except SchemaError:
            stats["schema_error"] += 1
            continue
        except ApiError:
            stats["api_error"] += 1
            continue
        if profile is None:
            stats["not_found"] += 1
            continue
        rows.append((user_id, describe(profile)))
        stats["written"] += 1
    return rows, stats


def write_csv(path: Path, rows: list[tuple[str, str]]) -> None:
    if path.exists():
        raise FileExistsError(f"{path} already exists; choose a new path")
    with NamedTemporaryFile("w", encoding="utf-8", newline="", dir=path.parent, delete=False) as pending:
        os.chmod(pending.name, 0o600)
        writer = csv.writer(pending)
        writer.writerow(["user_id", "description"])
        writer.writerows(rows)
    os.link(pending.name, path)
    os.unlink(pending.name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("requests", type=Path, help="Kafka request export (ts,user_id,status,results,...)")
    parser.add_argument("model", type=Path, help="The exact Model A file that will be live during enrollment")
    parser.add_argument("output", type=Path, help="New CSV to write (user_id,description)")
    parser.add_argument("--since", type=datetime.fromisoformat, default=None,
                        help="Only users seen at or after this time (same clock as the export)")
    parser.add_argument("--limit", type=int, default=4000, help="Most users to write (caps LLM calls)")
    parser.add_argument("--api", default="http://localhost:8085", help="User metadata API base URL")
    args = parser.parse_args()
    if args.limit < 2:
        parser.error("--limit must be at least 2 so both arms can get users")

    from service import load_model  # imported late so the tests need no model file

    model, digest = load_model(args.model)
    known = model["recommendations"]
    users = recent_unknown_users(read_requests(args.requests), known, args.since)
    del model
    rows, stats = build_rows(users, MetadataClient(args.api).get_user, args.limit)
    write_csv(args.output, rows)
    print(json.dumps({"model_sha256": digest, "candidates": len(users), **stats}, indent=2))


if __name__ == "__main__":
    main()
