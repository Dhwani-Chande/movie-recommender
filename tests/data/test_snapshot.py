"""Test the snapshot build: the time split in finalize_snapshot.py and build_snapshot.sh end to end.

build_snapshot.sh parses the raw log with awk for speed (the full log is 30 GB),
so the end-to-end test also checks that awk and kafka_parser agree on the same
quirky input.
"""

from collections import Counter
import contextlib
import gzip
import importlib.util
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from scripts.data.kafka_parser import ParseFailure, iter_events
from scripts.data.schema import check_event

try:
    import pandas as pd
except ImportError:  # pragma: no cover - pandas is only needed for the snapshot build
    pd = None

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts" / "data"


def load_finalize():
    spec = importlib.util.spec_from_file_location("finalize_snapshot", SCRIPTS / "finalize_snapshot.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def watches(rows):
    return pd.DataFrame(rows, columns=["user_id", "movie_id", "max_minute", "first_ts", "last_ts"]).assign(
        first_ts=lambda d: pd.to_datetime(d.first_ts), last_ts=lambda d: pd.to_datetime(d.last_ts))


def ratings(rows):
    return pd.DataFrame(rows, columns=["user_id", "movie_id", "rating", "ts"]).assign(ts=lambda d: pd.to_datetime(d.ts))


@unittest.skipIf(pd is None, "pandas is not installed")
class SplitTests(unittest.TestCase):
    def setUp(self):
        self.f = load_finalize()

    def test_latest_rating_kept(self):
        r = self.f.dedupe_ratings(ratings([
            (1, "a", 2, "2026-10-14T10:00"), (1, "a", 5, "2026-10-14T12:00"),
            (1, "a", 3, "2026-10-14T11:00"), (2, "a", 4, "2026-10-14T09:00"),
        ]))
        self.assertEqual(sorted(zip(r.user_id, r.rating)), [(1, 5), (2, 4)])

    def test_per_user_time_split(self):
        day = lambda d: f"2026-10-{d:02d}T00:00"
        w = watches(
            [(1, f"m{d}", 10, day(d), day(d)) for d in range(1, 11)]   # 10 movies -> last 2 to test
            + [(2, "x", 5, day(3), day(3)), (2, "y", 5, day(4), day(4))]  # 2 movies -> last 1 to test
            + [(3, "solo", 1, day(5), day(5))]                          # 1 movie  -> train only
        )
        r = ratings([(1, "m1", 4, day(2)), (1, "m9", 5, day(9)), (1, "m10", 3, day(12)), (3, "solo", 5, day(6))])
        _, (train_w, test_w, train_r, test_r) = self.f.split_by_time(w, r)

        self.assertEqual(sorted(test_w[test_w.user_id == 1].movie_id), ["m10", "m9"])
        self.assertEqual(list(test_w[test_w.user_id == 2].movie_id), ["y"])
        self.assertNotIn(3, set(test_w.user_id))
        self.assertEqual(len(train_w) + len(test_w), len(w))
        # no leakage: every user's training data ends before their first test movie starts
        for user, group in test_w.groupby("user_id"):
            cutoff = group.first_ts.min()
            self.assertTrue((train_w[train_w.user_id == user].first_ts < cutoff).all())
            self.assertTrue((train_r[train_r.user_id == user].ts < cutoff).all())
        self.assertEqual(sorted(test_r.movie_id), ["m10", "m9"])
        self.assertEqual(sorted(train_r.movie_id), ["m1", "solo"])

    def test_main_writes_split_and_readme(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            with gzip.open(out / "watches.csv.gz", "wt") as h:
                h.write("user_id,movie_id,max_minute,first_ts,last_ts\n"
                        "1,a,5,2026-10-01T00:00:00,2026-10-01T01:00:00\n1,b,9,2026-10-02T00:00:00,2026-10-02T01:00:00\n")
            with gzip.open(out / "ratings_events.csv.gz", "wt") as h:
                h.write("user_id,movie_id,rating,ts\n1,a,3,2026-10-01T02:00:00\n1,a,4,2026-10-01T03:00:00\n")
            with gzip.open(out / "requests.csv.gz", "wt") as h:
                h.write('ts,user_id,server,status,results,response_time\n2026-10-03T00:00:00,1,h,200,"a,b",12\n')
            (out / "stats.txt").write_text("  raw log stats: test\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.f.main(out)
            readme = (out / "README.txt").read_text()
            self.assertIn("by status: 200: 1", readme)
            self.assertIn("(1 older ones dropped)", readme)
            self.assertIn("raw log stats: test", readme)
            self.assertTrue(readme.endswith('parse_dates=["ts"])\n'))
            self.assertEqual(pd.read_csv(out / "ratings.csv.gz").rating.tolist(), [4])
            self.assertEqual(pd.read_csv(out / "split" / "test_watches.csv.gz").movie_id.tolist(), ["b"])
            self.assertFalse((out / "ratings_events.csv.gz").exists())


RAW_LOG = """\
% Waiting for group rebalance
2026-10-14T16:18:09,1,GET /data/m/a+2000/0.mpg
2026-10-14T16:18:09,1,GET /data/m/a+2000/0.mpg
2026-10-14T16:19,1,GET /data/m/a+2000/7.mpg
2026-10-14T16:20:00,1,GET /data/m/b+2001/0.mpg
2026-10-14T16:20:10,1,GET /rate/a+2000=4
2026-10-14T16:20:10,1,GET /rate/a+2000=4
2026-10-14T16:25:10,1,GET /rate/a+2000=2
2026-10-14T16:21:00,2,GET /data/m/external+affairs+/3.mpg
2026-10-14T16:22:00,2,GET /data/m/c+2002/1.mpg
2026-10-14T16:23:00,2,GET /rate/external+affairs+=5
2026-10-14T16:24:00,abc,GET /data/m/a+2000/1.mpg
2026-10-14T16:24:00,3,GET /data/m/a+2000/x.mpg
2026-10-14T16:24:00,3,GET /rate/a+2000=4.5
2026-10-23T21:12:56.338917268,2,recommendation request 131.193.32.34:8082, status 200, result: a+2000, b+2001, 327 ms
2026-10-23T21:12:57.1,3,recommendation request 131.193.32.34:8082, status 400, result: movie princess+mononoke+1997
 not found, 355 ms
2026-10-23T21:12:58,4,recommendation request 131.193.32.34:8082, status 0, result: java.net.SocketException: Connection reset, 1 ms
garbage line
"""


@unittest.skipIf(pd is None or shutil.which("bash") is None or shutil.which("awk") is None, "needs pandas, bash and awk")
class BuildSnapshotTests(unittest.TestCase):
    def test_end_to_end_matches_python_parser(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw.log"
            raw.write_text(RAW_LOG)
            out = Path(tmp) / "snap"
            subprocess.run(["bash", str(SCRIPTS / "build_snapshot.sh"), str(raw), str(out)], check=True,
                           capture_output=True, env={**os.environ, "PYTHON": sys.executable})
            w = pd.read_csv(out / "watches.csv.gz")
            r = pd.read_csv(out / "ratings.csv.gz")
            q = pd.read_csv(out / "requests.csv.gz")
            readme = (out / "README.txt").read_text()

            events = [e for e in iter_events(RAW_LOG.splitlines()) if not isinstance(e, ParseFailure) and not check_event(e)]
            kinds = Counter(e.kind for e in events)
            pairs = {(int(e.user_id), e.movie_id) for e in events if e.kind == "watch"}
            self.assertEqual(set(zip(w.user_id, w.movie_id)), pairs)
            self.assertEqual(len(q), kinds["request"])
            self.assertEqual(sorted(q.status), [0, 200, 400])
            self.assertEqual(q[q.status == 200].results.iloc[0], "a+2000,b+2001")
            self.assertEqual(q[q.status == 400].results.iloc[0], "movie princess+mononoke+1997 not found")
            self.assertEqual(w[(w.user_id == 1) & (w.movie_id == "a+2000")].max_minute.iloc[0], 7)
            # latest rating per (user, movie) is kept; the exact duplicate is dropped
            self.assertEqual(sorted(zip(r.user_id, r.movie_id, r.rating)), [(1, "a+2000", 2), (2, "external+affairs+", 5)])
            self.assertIn("1 split over 2 lines, rejoined", readme)
            self.assertTrue((out / "split" / "train_watches.csv.gz").is_file())
            self.assertFalse((out / "ratings_events.csv.gz").exists())
            with gzip.open(out / "split" / "test_watches.csv.gz", "rt") as handle:
                self.assertEqual(handle.readline().strip(), "user_id,movie_id,max_minute,first_ts,last_ts")


@unittest.skipIf(pd is None or shutil.which("bash") is None or shutil.which("awk") is None, "needs pandas, bash and awk")
class BuildFromDirectoryTests(unittest.TestCase):
    def test_reads_every_log_in_a_directory(self):
        lines = RAW_LOG.splitlines(keepends=True)
        request = next(line for line in lines if "status 200" in line)
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            raw.mkdir()
            (raw / "a_october.csv").write_text("".join(lines[:9]))
            (raw / "b_november.csv").write_text("".join(lines[9:]) + request)  # a collector restart repeats a request
            (raw / "notes.txt").write_text("not a log\n")
            out = Path(tmp) / "snap"
            subprocess.run(["bash", str(SCRIPTS / "build_snapshot.sh"), str(raw), str(out)], check=True,
                           capture_output=True, env={**os.environ, "PYTHON": sys.executable})
            q = pd.read_csv(out / "requests.csv.gz")
            w = pd.read_csv(out / "watches.csv.gz")
            readme = (out / "README.txt").read_text()
            self.assertEqual(len(q), 3)
            self.assertIn((2, "c+2002"), set(zip(w.user_id, w.movie_id)))  # from the second file
            self.assertIn(f"({len(lines) + 1} lines, 2 file(s))", readme)
            self.assertIn("2 duplicate events dropped", readme)  # the repeated rating and the repeated request

    def test_empty_directory_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(["bash", str(SCRIPTS / "build_snapshot.sh"), tmp, str(Path(tmp) / "out")],
                                    capture_output=True, text=True, env={**os.environ, "PYTHON": sys.executable})
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("no *.csv files", result.stderr)


if __name__ == "__main__":
    unittest.main()
