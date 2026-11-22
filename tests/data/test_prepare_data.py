"""Test prepare_data.py: cleaning, deduplication and the chronological split."""

from collections import Counter
import contextlib
import csv
import io
from pathlib import Path
import tempfile
import unittest

from scripts.data.prepare_data import FIELDS, clean_events, main

RAW_A = """2026-10-14T16:18:09,1,GET /data/m/a+2000/0.mpg
2026-10-14T16:18:09,1,GET /data/m/a+2000/0.mpg
2026-10-14T16:19,1,GET /data/m/a+2000/1.mpg
2026-10-14T16:20:10,1,GET /rate/a+2000=4
2026-10-14T16:20:11,2,GET /rate/b+2001=9
2026-10-14T16:20:12,2,GET /rate/b+2001=4.5
% Waiting for group rebalance
2026-10-14T16:21:00,3,recommendation request h:8082, status 200, result: a+2000, 12 ms
2026-10-14T16:21:01,3,recommendation request h:8082, status 400, result: movie x+2001
 not found, 355 ms
"""
RAW_B = """2026-10-14T16:19:00,1,GET /data/m/a+2000/1.mpg
2026-10-15T08:00:00,4,GET /data/m/c+2002/3.mpg
2026-10-15T09:00:00,4,GET /rate/c+2002=5
"""


def read(path):
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


class CleanEventsTests(unittest.TestCase):
    def test_counts(self):
        stats = Counter()
        events = clean_events(io.StringIO(RAW_A), stats)
        self.assertEqual([(e["event_type"], e["value"]) for e in events], [("watch", "1"), ("watch", "1"), ("rating", "4")])
        self.assertEqual(stats["exact_duplicates_removed"], 1)
        self.assertEqual(stats["invalid"], 1)            # rating 9
        self.assertEqual(stats["malformed"], 2)          # rating 4.5 and the kcat status line
        self.assertEqual(stats["malformed.bad_rating"], 1)
        self.assertEqual(stats["requests_skipped"], 2)   # telemetry, including the line split in two
        self.assertEqual(events[1]["timestamp"], "2026-10-14T16:19:00+00:00")


class MainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp))
        (self.tmp / "raw").mkdir()
        (self.tmp / "raw" / "a.csv").write_text(RAW_A)
        (self.tmp / "raw" / "b.csv").write_text(RAW_B)

    def run_main(self, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["--raw-dir", str(self.tmp / "raw"), "--output-dir", str(self.tmp / "out"), *extra])
        return out.getvalue()

    def test_outputs(self):
        summary = self.run_main("--test-fraction", "0.4")
        events = read(self.tmp / "out" / "clean_events.csv")
        train, test = read(self.tmp / "out" / "train.csv"), read(self.tmp / "out" / "test.csv")
        self.assertEqual(list(events[0]), FIELDS)
        # the 16:19 watch appears in both files with different timestamp spellings: kept once
        self.assertEqual(len(events), 5)
        self.assertEqual(events, sorted(events, key=lambda e: e["timestamp"]))
        self.assertEqual(train + test, events)
        self.assertEqual(len(train), 3)
        self.assertLessEqual(max(e["timestamp"] for e in train), min(e["timestamp"] for e in test))
        self.assertIn("exact_duplicates_removed=2", summary)
        self.assertIn("invalid=1", summary)

    def test_argument_errors(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                self.run_main("--test-fraction", "1")
            empty = self.tmp / "empty"
            empty.mkdir()
            with self.assertRaises(SystemExit):
                main(["--raw-dir", str(empty), "--output-dir", str(self.tmp / "out")])


if __name__ == "__main__":
    unittest.main()
