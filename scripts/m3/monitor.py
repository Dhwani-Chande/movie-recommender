"""Ingest movielog4 Kafka envelopes and serve an aggregate-only dashboard."""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import islice
import json
import math
import os
from pathlib import Path
import sqlite3
import sys
from threading import Thread
import time
from urllib.request import Request, urlopen

from scripts.data.drift import psi, psi_noise_floor
from scripts.data.kafka_parser import (
    ParseFailure, RateEvent, RecommendationEvent, WatchEvent, iter_events,
)
from scripts.m3.availability import Attempt, classify, request_time, submission_time
from scripts.online_eval.evaluate import open_csv

HOUR = 3600
DAY = 24 * HOUR
TOPIC = "movielog4"
REFERENCE = Path(__file__).resolve().parents[2] / "results/data_quality/reference_profile.json"


def open_database(path):
    db = sqlite3.connect(path, timeout=5)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS offsets (partition INTEGER PRIMARY KEY, position INTEGER);
        CREATE TABLE IF NOT EXISTS requests (
            ts REAL, user TEXT, movies TEXT, outcome TEXT, latency REAL
        );
        CREATE INDEX IF NOT EXISTS requests_time ON requests(ts);
        CREATE TABLE IF NOT EXISTS watches (
            user TEXT, movie TEXT, ts REAL, PRIMARY KEY(user, movie)
        ) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS watches_by_user_time ON watches(user, ts);
        CREATE TABLE IF NOT EXISTS distribution (
            hour INTEGER, feature TEXT, class TEXT, n INTEGER, PRIMARY KEY(hour, feature, class)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS progress (id INTEGER PRIMARY KEY CHECK(id=1), received_at REAL);
    """)
    return db


def ingest_batch(db, batch):
    categories = Counter()
    rows = []
    watches = []
    offsets = dict(db.execute("SELECT partition, position FROM offsets"))
    advanced = {}
    for line in batch:
        message = json.loads(line)
        if message.get("topic") != TOPIC or not isinstance(message.get("payload"), str):
            raise ValueError(f"Expected a kcat -J data envelope for {TOPIC}")
        partition, offset = int(message["partition"]), int(message["offset"])
        if offset <= offsets.get(partition, -1):
            continue
        advanced[partition] = offsets[partition] = offset
        for event in iter_events(message["payload"].splitlines()):
            if isinstance(event, ParseFailure):
                fields = event.line.split(",", 2)
                stamp = request_time(fields[0])
                if stamp is not None:
                    ts = stamp.timestamp()
                    categories[(int(ts // HOUR), "parse_failure", event.reason)] += 1
                    if len(fields) == 3 and fields[2].startswith("recommendation request "):
                        rows.append((ts, None, None, "invalid_telemetry", None))
                continue
            ts = event.timestamp.timestamp()
            hour = int(ts // HOUR)
            categories[(hour, "event_kind", event.kind)] += 1
            if isinstance(event, RecommendationEvent):
                outcome = classify(Attempt(event.timestamp, event.status, event.results, event.response_time_ms))
                valid = outcome in {"timely_success", "over_deadline"}
                rows.append((ts, event.user_id if valid else None,
                             ",".join(event.results) if valid else None, outcome, event.response_time_ms))
                categories[(hour, "request_status", str(event.status))] += 1
            elif isinstance(event, WatchEvent) and 0 <= event.minute <= 1440:
                watches.append((event.user_id, event.movie_id, ts))
            elif isinstance(event, RateEvent) and 1 <= event.rating <= 5:
                categories[(hour, "rating", str(event.rating))] += 1
    with db:
        db.executemany("INSERT INTO requests VALUES (?, ?, ?, ?, ?)", rows)
        db.executemany("""
            INSERT INTO watches VALUES (?, ?, ?)
            ON CONFLICT(user, movie) DO UPDATE SET ts=excluded.ts WHERE excluded.ts < watches.ts
        """, watches)
        db.executemany("""
            INSERT INTO distribution VALUES (?, ?, ?, ?)
            ON CONFLICT(hour, feature, class) DO UPDATE SET n=n+excluded.n
        """, ((*key, count) for key, count in categories.items()))
        db.executemany("INSERT OR REPLACE INTO offsets VALUES (?, ?)", advanced.items())
        if advanced:
            db.execute("INSERT OR REPLACE INTO progress VALUES (1, ?)", (time.time(),))


def ingest(db, stream):
    while batch := list(islice(stream, 500)):
        ingest_batch(db, batch)


def seed(db, watches):
    """Load known first watches so a rewatch does not count as a hit, as in the Milestone 2 metric."""
    with open_csv(watches) as source:
        rows = csv.DictReader(source)
        for batch in iter(lambda: list(islice(rows, 20_000)), []):
            known = [(row["user_id"], row["movie_id"], seen.timestamp())
                     for row in batch if (seen := request_time(row["first_ts"])) is not None]
            with db:
                db.executemany("""
                    INSERT INTO watches VALUES (?, ?, ?)
                    ON CONFLICT(user, movie) DO UPDATE SET ts=excluded.ts WHERE excluded.ts < watches.ts
                """, known)


def replay(db, requests, watches, ratings, cutoff):
    """Load a bounded window from one published, cleaned snapshot."""
    start = cutoff - DAY - 2 * HOUR
    with open_csv(requests) as source, db:
        rows = csv.DictReader(source)
        statuses = Counter()
        for batch in iter(lambda: list(islice(rows, 20_000)), []):
            events = []
            for row in batch:
                parsed = request_time(row["ts"])
                if parsed is None or not start <= (ts := parsed.timestamp()) <= cutoff:
                    continue
                statuses[(int(ts // HOUR), "request_status", row["status"])] += 1
                movies = tuple(movie.strip() for movie in row["results"].split(",")) if row["status"] == "200" else ()
                latency = float(row["response_time"])
                outcome = classify(Attempt(parsed, int(row["status"]), movies, latency))
                valid = outcome in {"timely_success", "over_deadline"}
                events.append((ts, row["user_id"] if valid else None,
                               ",".join(movies) if valid else None, outcome, latency))
            db.executemany("INSERT INTO requests VALUES (?, ?, ?, ?, ?)", events)
        db.executemany("INSERT INTO distribution VALUES (?, ?, ?, ?)", ((*key, n) for key, n in statuses.items()))
    with open_csv(watches) as source, db:
        def watch_rows():
            for row in csv.DictReader(source):
                time_observed = request_time(row["first_ts"])
                if time_observed is not None and start <= (ts := time_observed.timestamp()) <= cutoff:
                    yield row["user_id"], row["movie_id"], ts
        db.executemany("INSERT INTO watches VALUES (?, ?, ?)", watch_rows())
    if ratings:
        with open_csv(ratings) as source, db:
            counts = Counter()
            for row in csv.DictReader(source):
                time_observed = request_time(row["ts"])
                if time_observed is not None and start <= (ts := time_observed.timestamp()) <= cutoff:
                    counts[(int(ts // HOUR), "rating", row["rating"])] += 1
            db.executemany("INSERT INTO distribution VALUES (?, ?, ?, ?)", ((*key, n) for key, n in counts.items()))


def accuracy(db, now):
    # Close a one-hour exposure window only with 24 hours of observed follow-up.
    end = math.floor((now - 300 - DAY) / HOUR) * HOUR
    start = end - HOUR
    observed = db.execute("""
        SELECT count(DISTINCT CAST(ts / 3600 AS INTEGER)), max(ts)
        FROM requests WHERE ts >= ? AND ts < ?
    """, (start, end + DAY)).fetchone()
    if observed[0] < 25 or observed[1] is None or observed[1] < end + DAY - 120:
        return {"start_utc": stamp(start), "end_utc": stamp(end), "requests": 0, "hits": 0, "rate": None}
    count, hits = db.execute("""
        SELECT count(*), sum(EXISTS (
            SELECT 1 FROM watches w WHERE w.user=r.user AND w.ts>r.ts AND w.ts<=r.ts+86400
            AND instr(',' || r.movies || ',', ',' || w.movie || ',') > 0
        )) FROM requests r WHERE r.ts >= ? AND r.ts < ? AND r.movies IS NOT NULL
    """, (start, end)).fetchone()
    return {"start_utc": stamp(start), "end_utc": stamp(end), "requests": count,
            "hits": hits or 0, "rate": hits / count if count else None}


def stamp(when):
    return datetime.fromtimestamp(when, timezone.utc).isoformat()


def usage_cost(path, start, end, rate_in, rate_out):
    if path is None or not path.is_file():
        return {"calls": None, "input_tokens": None, "output_tokens": None, "estimated_usd": None}
    calls = failures = in_tokens = out_tokens = 0
    with path.open(encoding="utf-8") as source:
        for line in source:
            if not line.endswith("\n"):
                break
            row = json.loads(line)
            ts = datetime.fromisoformat(row["ts"]).timestamp()
            if start <= ts < end:
                calls += 1
                failures += row.get("error") is not None
                in_tokens += row["input_tokens"]
                out_tokens += row["output_tokens"]
    return {"calls": calls, "failed_calls": failures, "input_tokens": in_tokens, "output_tokens": out_tokens,
            "estimated_usd": (in_tokens * rate_in + out_tokens * rate_out) / 1_000_000}


def summarize(db, now, reference, hourly_rate, usage_log, token_rates, previous_accuracy=None):
    total, good, minutes = db.execute("""
        SELECT count(*), sum(outcome='timely_success'), count(DISTINCT CAST(ts/60 AS INTEGER))
        FROM requests WHERE ts>=? AND ts<?
    """, (now - 300, now)).fetchone()
    last_request = db.execute("SELECT max(ts) FROM requests WHERE ts<=?", (now,)).fetchone()[0]
    ingested = db.execute("SELECT received_at FROM progress").fetchone()
    hour_attempts = db.execute("SELECT count(*) FROM requests WHERE ts>=? AND ts<?",
                               (now - HOUR, now)).fetchone()[0]
    drift = {}
    final_hour = int(now // HOUR)
    for feature in ("rating", "event_kind", "request_status"):
        counts = dict(db.execute("""
            SELECT class, sum(n) FROM distribution WHERE feature=? AND hour>=? AND hour<? GROUP BY class
        """, (feature, final_hour - 6, final_hour)))
        baseline = reference["distributions"].get(feature, {})
        n_current, n_reference = sum(counts.values()), sum(baseline.values())
        excess = None
        if min(n_current, n_reference) >= 100:
            excess = max(0, psi(baseline, counts) -
                         psi_noise_floor(len(baseline.keys() | counts.keys()), n_reference, n_current))
        drift[feature] = {"adjusted_psi": excess, "observations": n_current}
    end = math.floor((now - 300 - DAY) / HOUR) * HOUR
    valid = (previous_accuracy and previous_accuracy["end_utc"] == stamp(end)
             and previous_accuracy["rate"] is not None)
    return {
        "as_of_utc": stamp(now),
        "availability": {"window_minutes": 5, "attempts": total, "timely": good or 0,
                         "observed_minute_buckets": minutes, "rate": good / total if total else None,
                         "request_lag_seconds": now - last_request if last_request is not None else None,
                         "collector_lag_seconds": max(0, now - ingested[0]) if ingested else None},
        "online_accuracy": previous_accuracy if valid else accuracy(db, now),
        "cost": {"serving_hourly_usd": hourly_rate,
                 "serving_usd_per_1000_requests_last_hour": hourly_rate * 1000 / hour_attempts if hour_attempts else None,
                 "llm_last_24_hours": usage_cost(usage_log, now - DAY, now, *token_rates)},
        "drift": drift,
    }


def alerts(summary, standby_ok):
    observed = summary["availability"]
    problems = set()
    if any(observed[lag] is None or observed[lag] >= 300
           for lag in ("collector_lag_seconds", "request_lag_seconds")):
        problems.add("kafka_telemetry_stale")
    if observed["observed_minute_buckets"] >= 5 and observed["rate"] < .95:
        problems.add("timely_success_below_95_percent")
    if standby_ok is False:
        problems.add("standby_unhealthy")
    return problems


def notify(webhook, name, active, report):
    entry = {"ts": report["as_of_utc"], "alert": name, "event": "firing" if active else "recovered",
             "mode": "live_monitor"}
    if webhook:
        body = {"text": f"Team 4 M3 {entry['event']}: {name} at {entry['ts']}"}
        try:
            request = Request(webhook, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
            with urlopen(request, timeout=3) as response:
                if not 200 <= response.status < 300:
                    raise OSError("Alert endpoint returned a non-success status")
            entry["delivery"] = "webhook_accepted"
        except (OSError, ValueError):
            entry["delivery"] = "webhook_retry"
    else:
        entry["delivery"] = "local_log"
    print(json.dumps(entry), file=sys.stderr, flush=True)
    return entry["delivery"] != "webhook_retry"


def render(report):
    def pct(rate):
        return "Awaiting eligible telemetry" if rate is None else f"{rate:.2%}"

    avail, acc, cost = (report[name] for name in ("availability", "online_accuracy", "cost"))
    tokens = cost["llm_last_24_hours"]
    spent = ("Awaiting token log" if tokens["estimated_usd"] is None else
             f"${tokens['estimated_usd']:.6f} · {tokens['calls']} calls")
    unit = cost["serving_usd_per_1000_requests_last_hour"]
    drift = [f"{name.replace('_', ' ').capitalize()} · " +
             ("insufficient data" if row["adjusted_psi"] is None else f"adjusted PSI {row['adjusted_psi']:.3f}")
             for name, row in report["drift"].items()]
    panels = (
        ("Kafka availability", pct(avail["rate"]), [f"{avail['timely']:,} of {avail['attempts']:,} attempts under 800 ms in five minutes"]),
        ("24-hour hit rate", pct(acc["rate"]), [f"{acc['hits']:,} hits in {acc['requests']:,} mature responses",
                                                f"Exposure hour starts {acc['start_utc']}"]),
        ("Serving and token cost", f"${cost['serving_hourly_usd']:.3f} per VM hour",
         [f"${unit:.4f} per 1,000 requests" if unit is not None else "Awaiting request traffic", f"LLM in last 24 hours · {spent}"]),
        ("Data drift", "Six completed hours", drift),
    )
    cards = "".join(f"<section><h2>{html.escape(title)}</h2><p class='value'>{html.escape(value)}</p>"
                    + "".join(f"<p>{html.escape(line)}</p>" for line in detail) + "</section>"
                    for title, value, detail in panels)
    mode = "Historical replay" if report.get("mode") == "historical_replay" else "Live telemetry"
    state = ", ".join(report.get("alerts", [])) or "No alerts reported"
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' "
            "content='width=device-width,initial-scale=1'><meta http-equiv='refresh' content='30'>"
            "<title>Team 4 monitoring</title><style>"
            "body{font:16px system-ui;color:#142a33;background:#f0f5f4;margin:0;padding:40px}"
            "main{max-width:1080px;margin:auto}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:18px}"
            "section{background:white;border:1px solid #c4d4d1;padding:22px;border-radius:12px}h1{font-size:36px;margin-bottom:8px}"
            "h2{font-size:19px;margin:0}.value{font-weight:700;font-size:26px;color:#126354}p{line-height:1.45}"
            "</style></head><body><main><h1>Team 4 recommendation monitoring</h1>"
            f"<p>{mode} · {html.escape(report['as_of_utc'])} · {html.escape(state)}</p>"
            f"<div class='grid'>{cards}</div><p><a href='/metrics.json'>Aggregate JSON</a></p></main></body></html>")


def serve(args, reference):
    latest = {}

    def refresh():
        with open_database(args.database) as db:
            sent = set()
            while True:
                now = args.as_of.timestamp() if args.as_of else time.time()
                try:
                    report = summarize(db, now, reference, args.vm_hourly_usd, args.token_log,
                                       (args.input_price, args.output_price), latest.get("online_accuracy"))
                    if args.as_of:
                        report["mode"] = "historical_replay"
                    else:
                        standby_ok = None
                        if args.standby_probe:
                            try:
                                with urlopen(args.standby_probe, timeout=.75) as response:
                                    standby_ok = response.status == 200
                            except OSError:
                                standby_ok = False
                        current = alerts(report, standby_ok)
                        report["alerts"] = sorted(current)
                        for name in sorted(current ^ sent):
                            if notify(args.webhook, name, name in current, report):
                                sent.symmetric_difference_update({name})
                    latest.update(report)
                except (OSError, sqlite3.Error, ValueError) as error:
                    print(f"Monitor refresh failed: {type(error).__name__}", file=sys.stderr, flush=True)
                time.sleep(args.interval)

    class Dashboard(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in {"/", "/metrics.json"}:
                self.send_error(404)
                return
            if not latest:
                self.send_error(503, "Waiting for telemetry")
                return
            data = latest.copy()
            is_json = self.path.endswith(".json")
            content = (json.dumps(data, allow_nan=False) if is_json else render(data)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json" if is_json else "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

    args.webhook = os.environ.get("M3_ALERT_WEBHOOK")
    with ThreadingHTTPServer((args.bind, args.port), Dashboard) as dashboard:
        Thread(target=refresh, daemon=True).start()
        dashboard.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ingest")
    commands.add_parser("seed").add_argument("watches", type=Path, help="watches.csv.gz of the latest snapshot")
    past = commands.add_parser("replay")
    past.add_argument("requests", type=Path)
    past.add_argument("watches", type=Path)
    past.add_argument("--ratings", type=Path)
    past.add_argument("--as-of", required=True, type=submission_time)
    view = commands.add_parser("serve")
    view.add_argument("--as-of", type=submission_time)
    view.add_argument("--reference", type=Path, default=REFERENCE)
    view.add_argument("--bind", default="127.0.0.1")
    view.add_argument("--port", type=int, default=18090)
    view.add_argument("--interval", type=int, default=30)
    view.add_argument("--standby-probe")
    view.add_argument("--token-log", type=Path)
    view.add_argument("--vm-hourly-usd", type=float, default=.192)
    view.add_argument("--input-price", type=float, default=.075)
    view.add_argument("--output-price", type=float, default=.30)
    args = parser.parse_args()
    try:
        if args.command == "ingest":
            args.database.touch(mode=0o600, exist_ok=True)
            with open_database(args.database) as db:
                ingest(db, sys.stdin)
        elif args.command == "seed":
            args.database.touch(mode=0o600, exist_ok=True)
            with open_database(args.database) as db:
                seed(db, args.watches)
        elif args.command == "replay":
            args.database.touch(mode=0o600, exist_ok=False)
            with open_database(args.database) as db:
                replay(db, args.requests, args.watches, args.ratings, args.as_of.timestamp())
        else:
            if args.interval < 1 or any(not math.isfinite(v) or v < 0 for v in (
                args.vm_hourly_usd, args.input_price, args.output_price,
            )):
                parser.error("Use a positive refresh interval and nonnegative finite price inputs")
            args.database.touch(mode=0o600, exist_ok=True)
            serve(args, json.loads(args.reference.read_text(encoding="utf-8")))
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"Monitoring failed: {error}\n")


if __name__ == "__main__":
    main()
