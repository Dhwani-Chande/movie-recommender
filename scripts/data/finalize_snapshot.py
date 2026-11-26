"""Second stage of build_snapshot.sh: dedupe ratings, build the train/test split, write README.

Usage: finalize_snapshot.py <snapshot_dir>
Reads  watches.csv.gz, ratings_events.csv.gz, requests.csv.gz, stats.txt from <share_dir>.
Writes ratings.csv.gz, split/{train,test}_{watches,ratings}.csv.gz, README.txt.

Split rule (per user, by time, so no future data leaks into training):
  - a user's watched movies are ordered by first_ts
  - users with >= 2 movies: the most recent 20% (at least 1) go to test
  - the user's cutoff is the first_ts of their earliest test movie;
    their ratings at or after the cutoff go to test, earlier ones to train
  - users with 1 movie: everything goes to train
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

TEST_FRAC = 0.2
TS_FMT = "%Y-%m-%dT%H:%M:%S"


def dedupe_ratings(events: pd.DataFrame) -> pd.DataFrame:
    """A user can rate the same movie more than once; keep their latest rating."""
    return (events.sort_values("ts", kind="stable")
                  .drop_duplicates(["user_id", "movie_id"], keep="last")
                  .reset_index(drop=True))


def split_by_time(w: pd.DataFrame, r: pd.DataFrame, test_frac: float = TEST_FRAC):
    """Per-user time split (see module docstring). Returns sorted watches and
    (train_w, test_w, train_r, test_r)."""
    w = w.sort_values(["user_id", "first_ts", "movie_id"], kind="stable").reset_index(drop=True)
    n = w.groupby("user_id")["movie_id"].transform("size")
    k = (n * test_frac).round().clip(lower=1).where(n >= 2, 0)
    rank_from_end = w.groupby("user_id").cumcount(ascending=False)
    is_test = rank_from_end < k

    cutoff = w[is_test].groupby("user_id")["first_ts"].min()
    r_cut = r["user_id"].map(cutoff)
    r_test = r_cut.notna() & (r["ts"] >= r_cut)
    return w, (w[~is_test], w[is_test], r[~r_test], r[r_test])


def main(out: Path) -> None:
    w = pd.read_csv(out / "watches.csv.gz", parse_dates=["first_ts", "last_ts"])
    events = pd.read_csv(out / "ratings_events.csv.gz", parse_dates=["ts"])
    requests = pd.read_csv(out / "requests.csv.gz")

    r = dedupe_ratings(events)
    r.to_csv(out / "ratings.csv.gz", index=False, date_format=TS_FMT)

    w, (train_w, test_w, train_r, test_r) = split_by_time(w, r)
    split = out / "split"
    split.mkdir(exist_ok=True)
    train_w.to_csv(split / "train_watches.csv.gz", index=False, date_format=TS_FMT)
    test_w.to_csv(split / "test_watches.csv.gz", index=False, date_format=TS_FMT)
    train_r.to_csv(split / "train_ratings.csv.gz", index=False, date_format=TS_FMT)
    test_r.to_csv(split / "test_ratings.csv.gz", index=False, date_format=TS_FMT)
    (out / "ratings_events.csv.gz").unlink()

    ts_min = min(w["first_ts"].min(), r["ts"].min())
    ts_max = max(w["last_ts"].max(), r["ts"].max())
    stats = (out / "stats.txt").read_text().rstrip()
    status_counts = requests["status"].value_counts().sort_index()
    status_summary = ", ".join(f"{s}: {c:,}" for s, c in status_counts.items()) or "none yet"
    built = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")

    (out / "README.txt").write_text(f"""movielog4 data snapshot (team 4), built {built}
Events from {ts_min:%Y-%m-%dT%H:%M:%S} to {ts_max:%Y-%m-%dT%H:%M:%S} UTC.

FILES
  watches.csv.gz    {len(w):>9,} rows  one row per (user, movie) the user streamed
  ratings.csv.gz    {len(r):>9,} rows  one row per (user, movie) rating, latest rating kept
  requests.csv.gz   {len(requests):>9,} rows  recommendation requests the grader sent our API
                    by status: {status_summary}
  split/train_watches.csv.gz  {len(train_w):>9,} rows
  split/test_watches.csv.gz   {len(test_w):>9,} rows
  split/train_ratings.csv.gz  {len(train_r):>9,} rows
  split/test_ratings.csv.gz   {len(test_r):>9,} rows

COLUMNS
  watches:  user_id, movie_id, max_minute, first_ts, last_ts
            max_minute = furthest minute reached (0 = only started the movie)
  ratings:  user_id, movie_id, rating (1-5), ts
  requests: ts, user_id, server, status, results, response_time (ms)
            status 200: results = the comma-separated movie IDs we returned
            otherwise:  results = the grader's error message, e.g. "movie X not found"
                        (400) or "java.net.SocketException: Connection reset" (0)
  movie_id is the slug the platform uses (e.g. the+matrix+1999). Return these exact
  strings from /recommend. Some look odd (accents dropped, trailing +); that is how the
  stream sends them.

TRAIN/TEST SPLIT  (use this so every model is evaluated on the same data)
  {w.user_id.nunique():,} users. For each user, watched movies are ordered by first_ts.
  Users with 2+ movies: the most recent {TEST_FRAC:.0%} (at least 1) are test.
  The user's ratings from the first test movie onward are test too, so nothing
  in train happens after something in test for the same user.
  Users with 1 movie: train only.
  Test users: {test_w.user_id.nunique():,}

CLEANING
  - Raw log: 1 line per minute streamed; collapsed to 1 row per (user, movie).
  - Timestamps without seconds (e.g. 2026-10-14T16:19) were padded to :00.
  - Exact duplicate events (from collector restarts) removed.
  - Repeated ratings of the same movie: only the latest kept
    ({len(events) - len(r):,} older ones dropped).
  - Lines that don't parse (truncated or collector status messages) dropped.
{stats}

LOAD
  import pandas as pd
  w = pd.read_csv("watches.csv.gz", parse_dates=["first_ts", "last_ts"])
  r = pd.read_csv("ratings.csv.gz", parse_dates=["ts"])
  train = pd.read_csv("split/train_ratings.csv.gz", parse_dates=["ts"])
""")
    print((out / "README.txt").read_text())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
