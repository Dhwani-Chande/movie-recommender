"""Extend a published snapshot with a newer one and rebuild the train/test split.

Usage: merge_snapshot.py <old_snapshot_dir> <new_snapshot_dir> <out_dir>

Kafka keeps only 7 days, so a new training snapshot is the last published one plus whatever was
collected since. Both inputs are build_snapshot.sh outputs. Watches keep each user and movie's
earliest start, latest time and furthest minute; ratings keep the latest. The split rule is the one
in finalize_snapshot.py. Requests are not merged: use the new snapshot's requests.csv.gz.
"""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.data.finalize_snapshot import TS_FMT, dedupe_ratings, split_by_time  # noqa: E402

KEY = ["user_id", "movie_id"]


def merge_watches(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """One row per (user, movie) over both inputs."""
    both = pd.concat([old, new], ignore_index=True)
    merged = both.groupby(KEY, sort=False, as_index=False).agg(
        max_minute=("max_minute", "max"), first_ts=("first_ts", "min"), last_ts=("last_ts", "max"))
    return merged.sort_values(["first_ts", *KEY], kind="stable").reset_index(drop=True)


def merge_ratings(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    return dedupe_ratings(pd.concat([old, new], ignore_index=True))


def main(old: Path, new: Path, out: Path) -> None:
    out.mkdir(parents=True)  # refuse to overwrite an existing snapshot
    split = out / "split"
    split.mkdir()
    watches = merge_watches(*(pd.read_csv(d / "watches.csv.gz", parse_dates=["first_ts", "last_ts"]) for d in (old, new)))
    ratings = merge_ratings(*(pd.read_csv(d / "ratings.csv.gz", parse_dates=["ts"]) for d in (old, new)))
    ordered, (train_w, test_w, train_r, test_r) = split_by_time(watches, ratings)
    for frame, path in ((watches, out / "watches.csv.gz"), (ratings, out / "ratings.csv.gz"),
                        (train_w, split / "train_watches.csv.gz"), (test_w, split / "test_watches.csv.gz"),
                        (train_r, split / "train_ratings.csv.gz"), (test_r, split / "test_ratings.csv.gz")):
        frame.to_csv(path, index=False, date_format=TS_FMT)
    summary = (f"movielog4 snapshot: {old.name} extended with {new.name}\n"
               f"Watch starts from {watches.first_ts.min()} to {watches.first_ts.max()} UTC\n"
               f"{len(watches):,} watches, {len(ratings):,} ratings, {ordered.user_id.nunique():,} users\n"
               f"split: {len(train_w):,} train and {len(test_w):,} test watches, {test_w.user_id.nunique():,} test users\n")
    (out / "README.txt").write_text(summary)
    print(summary)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("usage: merge_snapshot.py <old_snapshot_dir> <new_snapshot_dir> <out_dir>")
    main(*(Path(arg) for arg in sys.argv[1:]))
