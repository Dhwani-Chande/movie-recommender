"""Split a kcat dump into the request and first-watch CSVs the experiment analysis reads."""
import csv, gzip, sys
from scripts.data.kafka_parser import RecommendationEvent, WatchEvent, iter_events

requests_path, watches_path, users_csv = sys.argv[1:4]
users = {row["user_id"] for row in csv.DictReader(open(users_csv))}
seen = set()
sys.stdin.reconfigure(errors="replace")
with gzip.open(requests_path, "wt", newline="") as r, gzip.open(watches_path, "wt", newline="") as w:
    req, wat = csv.writer(r), csv.writer(w)
    req.writerow(["ts", "user_id", "status", "results", "response_time"])
    wat.writerow(["first_ts", "user_id", "movie_id"])
    for event in iter_events(sys.stdin):
        if isinstance(event, RecommendationEvent):
            req.writerow([event.timestamp.isoformat(), event.user_id, event.status, ",".join(event.results), event.response_time_ms])
        elif isinstance(event, WatchEvent) and event.user_id in users and (event.user_id, event.movie_id) not in seen:
            seen.add((event.user_id, event.movie_id))
            wat.writerow([event.timestamp.isoformat(), event.user_id, event.movie_id])
