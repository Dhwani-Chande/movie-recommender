"""Prepare an immutable experiment cohort from authorized self-descriptions."""

import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from scripts.cold_start.llm import DEFAULT_MODEL, clean_description, description_to_genres
from scripts.data.ids import is_valid_user_id
from scripts.m3.cohort import arm_for, token_for
from scripts.model_a.retrain import sha256
from service import load_model


def prepare(input_path, model_path, output, usage_path, study, start, end, limit, key):
    if output.exists() or usage_path.exists():
        raise FileExistsError("Choose new cohort and token-log paths.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", study):
        raise ValueError("Invalid experiment ID.")
    if not datetime.now(timezone.utc) < start < end or len(key) < 32 or limit < 1:
        raise ValueError("Use a future enrollment window, a 32-byte key and a positive treatment limit.")
    model, digest = load_model(model_path)
    entries = {}
    with input_path.open(encoding="utf-8", newline="") as source:
        rows = csv.DictReader(source)
        if not {"user_id", "description"}.issubset(rows.fieldnames or ()):
            raise ValueError("The approved input requires user_id and description columns.")
        for row in rows:
            user = row["user_id"]
            description = clean_description(row["description"])
            if not is_valid_user_id(user) or not description or user in model["recommendations"]:
                continue
            token = token_for(key, user)
            if token in entries:
                raise ValueError("The approved input repeats an eligible user.")
            entries[token] = description
    del model
    arms = {token: arm_for(key, study, token) for token in entries}
    treatment = sum(arm == "treatment" for arm in arms.values())
    if not 0 < treatment < len(entries):
        raise ValueError("The enrolled input must contain users in both arms.")
    if treatment > limit:
        raise ValueError(f"This input assigns {treatment} LLM calls, above the limit of {limit}.")
    genres = {}
    provider_model = os.environ.get("COLD_START_MODEL", DEFAULT_MODEL)
    with usage_path.open("x", encoding="utf-8") as usage:
        usage_path.chmod(0o600)
        for token, description in entries.items():
            if arms[token] == "control":
                genres[token] = []
                continue
            result = description_to_genres(description, model=provider_model)
            genres[token] = result.genres
            usage.write(json.dumps({
                "ts": datetime.now(timezone.utc).isoformat(), "model": provider_model,
                "input_tokens": result.prompt_tokens, "output_tokens": result.completion_tokens,
                "error": result.error,
            }) + "\n")
            usage.flush()
    if sha256(model_path) != digest:
        raise ValueError("The pinned model changed during cohort preparation.")
    if datetime.now(timezone.utc) >= start:
        raise ValueError("Cohort preparation finished after enrollment start. Preserve the token log.")
    cohort = {"study": study, "model_sha256": digest, "start_utc": start.isoformat(),
              "end_utc": end.isoformat(), "users": genres}
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent) as pending:
        json.dump(cohort, pending)
        pending.flush()
        os.link(pending.name, output)
    return {"study": study, "model_sha256": digest, "control": len(entries) - treatment,
            "treatment": treatment, "treatment_with_genres": sum(bool(entry) for entry in genres.values())}


def utc(value):
    time = datetime.fromisoformat(value)
    if time.utcoffset() != timezone.utc.utcoffset(None):
        raise argparse.ArgumentTypeError("Use a UTC timestamp with Z or +00:00.")
    return time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("descriptions", "model", "cohort", "usage"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--study", required=True)
    parser.add_argument("--start", required=True, type=utc)
    parser.add_argument("--end", required=True, type=utc)
    parser.add_argument("--max-treatment-calls", required=True, type=int)
    args = parser.parse_args()
    try:
        result = prepare(args.descriptions, args.model, args.cohort, args.usage, args.study, args.start,
                         args.end, args.max_treatment_calls, os.environ.get("M3_PROVENANCE_KEY", "").encode())
    except (OSError, ValueError) as error:
        parser.exit(1, f"Cohort preparation failed: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
