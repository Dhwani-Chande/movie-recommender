#!/usr/bin/env python3
"""Profile a window of movielog4 data and check it against a reference profile.

Build a profile from a Kafka log (a file, or ``-`` for stdin), optionally
sampling the /user and /movie APIs for the users and movies seen in it:

    kcat -b localhost:9092 -t movielog4 -C -o -100000 -e -q \\
      | python -m scripts.data.check_quality profile - --api http://localhost:8085 \\
          --catalog data/snapshot/watches.csv.gz --out results/data_quality/current.json

Compare two profiles and write a report; exits 1 if anything reaches --fail-on:

    python -m scripts.data.check_quality compare results/data_quality/reference_profile.json \\
        results/data_quality/current.json --report results/data_quality/report.md

``check`` does both in one step. ``summarize`` tabulates many profiles against one
reference (see scripts/data/quality_history.sh, which samples the whole topic):

    python -m scripts.data.check_quality summarize --reference results/data_quality/reference_profile.json \
        results/data_quality/history/profile_*.json --out results/data_quality/history/summary.md
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys
from typing import Any, Iterable, TextIO

from scripts.data.api_client import ApiError, ApiUnavailable, MetadataClient
from scripts.data.drift import (
    DEFAULT_THRESHOLDS, SEVERITY_ORDER, ProfileBuilder, compare, findings_as_dicts, render_report, render_summary,
    summary_row, worst,
)
from scripts.data.kafka_parser import ParseFailure, iter_events
from scripts.data.schema import SchemaError


def open_text(path: str) -> TextIO:
    if path == "-":
        return io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")
    opener = gzip.open if path.endswith(".gz") else open
    return opener(path, "rt", encoding="utf-8", errors="replace")


def head(lines: Iterable[str], limit: int | None) -> Iterable[str]:
    for number, line in enumerate(lines):
        if limit is not None and number >= limit:
            return
        yield line


def load_catalog(path: str) -> set[str]:
    """Known movie IDs: a CSV with a movie_id column (e.g. snapshot watches.csv.gz) or one ID per line."""
    with open_text(path) as handle:
        first = handle.readline()
        if "movie_id" in first.strip().split(","):
            reader = csv.DictReader(io.StringIO(first + handle.read()))
            return {row["movie_id"] for row in reader if row.get("movie_id")}
        return {line.strip() for line in [first, *handle] if line.strip()}


def sample(ids: set[str], n: int, seed: str) -> list[str]:
    """A deterministic sample: the same window always queries the same IDs."""
    return sorted(ids, key=lambda i: hashlib.sha256(f"{seed}:{i}".encode()).digest())[:n]


def sample_api(builder: ProfileBuilder, client: MetadataClient, users: list[str], movies: list[str]) -> None:
    for kind, ids, get, add in (("user", users, client.get_user, builder.add_user),
                                ("movie", movies, client.get_movie, builder.add_movie)):
        for item in ids:
            try:
                result = get(item)
            except SchemaError as error:
                builder.add_api_outcome(kind, "schema_error")
                builder.add_example(f"{kind}_api.schema_error", f"{item}: {error}")
                continue
            except ApiUnavailable as error:
                builder.add_api_outcome(kind, "unavailable")
                builder.add_example(f"{kind}_api.unavailable", str(error))
                continue
            except ApiError as error:
                builder.add_api_outcome(kind, "error")
                builder.add_example(f"{kind}_api.error", str(error))
                continue
            if result is None:
                builder.add_api_outcome(kind, "not_found")
            else:
                add(result)


def build_profile(args: argparse.Namespace) -> dict[str, Any]:
    catalog = load_catalog(args.catalog) if args.catalog else None
    builder = ProfileBuilder(known_movies=catalog)
    users: set[str] = set()
    movies: set[str] = set()
    with open_text(args.log) as handle:
        for result in iter_events(head(handle, args.max_lines)):
            builder.add(result)
            if not isinstance(result, ParseFailure):
                users.add(result.user_id)
                if hasattr(result, "movie_id"):
                    movies.add(result.movie_id)
    if args.api:
        client = MetadataClient(args.api, timeout=args.api_timeout)
        sample_api(builder, client, sample(users, args.sample_users, "user"), sample(movies, args.sample_movies, "movie"))
    return builder.build(source=args.label or args.log)


def write_json(path: str, data: Any) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def report(reference: dict[str, Any], current: dict[str, Any], args: argparse.Namespace) -> int:
    thresholds = dict(DEFAULT_THRESHOLDS)
    if args.thresholds:
        thresholds.update(json.loads(Path(args.thresholds).read_text()))
    findings = compare(reference, current, thresholds)
    text = render_report(findings, reference, current)
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(text)
    if args.findings:
        write_json(args.findings, findings_as_dicts(findings))
    sys.stdout.write(text)
    level = worst(findings)
    failed = args.fail_on != "never" and SEVERITY_ORDER[level] >= SEVERITY_ORDER[args.fail_on]
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def profile_options(p: argparse.ArgumentParser) -> None:
        p.add_argument("log", help="raw Kafka log (.csv/.gz), or - for stdin")
        p.add_argument("--max-lines", type=int, default=None)
        p.add_argument("--catalog", help="known movie IDs, e.g. the training snapshot's watches.csv.gz")
        p.add_argument("--api", help="metadata API base URL, e.g. http://localhost:8085; omit to skip API checks")
        p.add_argument("--api-timeout", type=float, default=2.0)
        p.add_argument("--sample-users", type=int, default=200)
        p.add_argument("--sample-movies", type=int, default=200)
        p.add_argument("--label", help="name for this window in reports (default: the log path)")

    def thresholds_option(p: argparse.ArgumentParser) -> None:
        p.add_argument("--thresholds", help="JSON file overriding DEFAULT_THRESHOLDS")

    def compare_options(p: argparse.ArgumentParser) -> None:
        p.add_argument("--report", help="write the Markdown report here")
        p.add_argument("--findings", help="write findings as JSON here")
        thresholds_option(p)
        p.add_argument("--fail-on", choices=["alert", "warn", "never"], default="alert")

    p = sub.add_parser("profile", help="build a profile from a Kafka log")
    profile_options(p)
    p.add_argument("--out", required=True)

    p = sub.add_parser("compare", help="compare a current profile with a reference")
    p.add_argument("reference")
    p.add_argument("current")
    compare_options(p)

    p = sub.add_parser("check", help="profile a Kafka log and compare it with a reference")
    profile_options(p)
    p.add_argument("--reference", required=True)
    p.add_argument("--save-profile", help="also write the new profile here")
    compare_options(p)

    p = sub.add_parser("summarize", help="tabulate many profiles against one reference")
    p.add_argument("profiles", nargs="+")
    p.add_argument("--reference", required=True)
    p.add_argument("--out", help="write the Markdown table here")
    p.add_argument("--json", help="write the rows as JSON here")
    thresholds_option(p)

    args = parser.parse_args(argv)
    if args.command == "summarize":
        reference = json.loads(Path(args.reference).read_text())
        thresholds = json.loads(Path(args.thresholds).read_text()) if args.thresholds else None
        rows = [summary_row(reference, json.loads(Path(path).read_text()), thresholds) for path in args.profiles]
        text = render_summary(rows)
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(text)
        if args.json:
            write_json(args.json, rows)
        sys.stdout.write(text)
        return 0
    if args.command == "profile":
        write_json(args.out, build_profile(args))
        return 0
    if args.command == "compare":
        return report(json.loads(Path(args.reference).read_text()), json.loads(Path(args.current).read_text()), args)
    current = build_profile(args)
    if args.save_profile:
        write_json(args.save_profile, current)
    return report(json.loads(Path(args.reference).read_text()), current, args)


if __name__ == "__main__":
    sys.exit(main())
