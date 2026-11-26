"""Test the check_quality command line: profile, compare, check, and API sampling."""

import contextlib
import gzip
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.data import check_quality
from scripts.data.api_client import ApiError, ApiUnavailable
from scripts.data.check_quality import load_catalog, main, sample
from scripts.data.schema import MovieInfo, SchemaError, UserProfile, Violation


def lines(ratings=(1, 2, 3, 4, 5), junk=0):
    out = [f"2026-11-01T10:{i % 60:02d}:00,{i % 300},GET /data/m/movie+{i % 40}/{i % 120}.mpg" for i in range(2000)]
    out += [f"2026-11-01T11:00:00,{i},GET /rate/movie+{i % 40}={ratings[i % len(ratings)]}" for i in range(300)]
    out += [f"2026-11-01T12:00:00,{i},recommendation request h:8082, status 200, result: m+{i}, m+{i + 1}, 30 ms"
            for i in range(300)]
    return "\n".join(out + ["junk"] * junk) + "\n"


class FakeClient:
    """Stands in for MetadataClient: one user/movie of each outcome."""

    def __init__(self, base_url, timeout):
        self.base_url = base_url

    def get_user(self, user_id):
        n = int(user_id) % 5
        if n == 0:
            raise SchemaError("user", [Violation("age", "out_of_range")])
        if n == 1:
            raise ApiUnavailable("timeout")
        if n == 2:
            raise ApiError("HTTP 418")
        if n == 3:
            return None
        return UserProfile(user_id, 30, "writer", "F")

    def get_movie(self, movie_id):
        return MovieInfo(movie_id, "T", ("Drama",))


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp))
        (self.tmp / "ref.log").write_text(lines())
        (self.tmp / "same.log").write_text(lines())
        (self.tmp / "bad.log").write_text(lines(ratings=(1, 1, 1, 2), junk=100))

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main([str(a) for a in args])
        return code, out.getvalue()

    def test_profile_then_compare(self):
        ref, same, bad, head = (self.tmp / f"{n}.json" for n in ("ref", "same", "bad", "head"))
        self.assertEqual(self.run_cli("profile", self.tmp / "ref.log", "--out", ref, "--label", "October")[0], 0)
        self.run_cli("profile", self.tmp / "same.log", "--out", same)
        self.run_cli("profile", self.tmp / "bad.log", "--out", bad)
        self.run_cli("profile", self.tmp / "bad.log", "--out", head, "--max-lines", 1000)
        self.assertEqual(json.loads(ref.read_text())["meta"]["source"], "October")
        self.assertEqual(json.loads(head.read_text())["counts"]["lines"], 1000)

        code, text = self.run_cli("compare", ref, same)
        self.assertEqual(code, 0)
        self.assertIn("Overall: **OK**", text)

        report, findings = self.tmp / "out" / "report.md", self.tmp / "out" / "findings.json"
        code, text = self.run_cli("compare", ref, bad, "--report", report, "--findings", findings)
        self.assertEqual(code, 1)
        self.assertEqual(report.read_text(), text)
        metrics = {f["metric"]: f["severity"] for f in json.loads(findings.read_text())}
        self.assertEqual((metrics["parse_failure_rate"], metrics["rating"]), ("alert", "alert"))

    def test_fail_on_levels(self):
        ref = self.tmp / "ref.json"
        self.run_cli("profile", self.tmp / "ref.log", "--out", ref)
        thresholds = self.tmp / "t.json"
        thresholds.write_text(json.dumps({"psi.warn": 0.0, "psi.alert": 100}))
        bad = ["check", self.tmp / "bad.log", "--reference", ref]
        self.assertEqual(self.run_cli(*bad, "--fail-on", "never")[0], 0)
        self.assertEqual(self.run_cli(*bad, "--fail-on", "alert")[0], 1)
        same = ["check", self.tmp / "same.log", "--reference", ref, "--thresholds", thresholds]
        self.assertEqual(self.run_cli(*same, "--fail-on", "alert")[0], 0)

    def test_check_saves_profile_and_reads_gzip_and_stdin(self):
        ref = self.tmp / "ref.json"
        self.run_cli("profile", self.tmp / "ref.log", "--out", ref)
        with gzip.open(self.tmp / "same.log.gz", "wt") as handle:
            handle.write(lines())
        saved = self.tmp / "saved.json"
        code, _ = self.run_cli("check", self.tmp / "same.log.gz", "--reference", ref, "--save-profile", saved)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(saved.read_text())["counts"]["lines"], 2600)

        stdin = io.TextIOWrapper(io.BytesIO(lines().encode()))
        with patch.object(sys, "stdin", stdin):
            code, _ = self.run_cli("check", "-", "--reference", ref)
        self.assertEqual(code, 0)

    def test_api_sampling_and_catalog(self):
        catalog = self.tmp / "watches.csv.gz"
        with gzip.open(catalog, "wt") as handle:
            handle.write("user_id,movie_id,max_minute,first_ts,last_ts\n1,movie+1,5,x,y\n2,movie+2,5,x,y\n")
        out = self.tmp / "p.json"
        with patch.object(check_quality, "MetadataClient", FakeClient):
            self.run_cli("profile", self.tmp / "ref.log", "--out", out, "--api", "http://api", "--catalog", catalog,
                         "--sample-users", 10, "--sample-movies", 4)
        p = json.loads(out.read_text())
        outcomes = p["distributions"]["api_outcome"]
        self.assertEqual(sum(v for k, v in outcomes.items() if k.startswith("user.")), 10)
        self.assertEqual(outcomes["movie.ok"], 4)
        self.assertTrue({"user_api.schema_error", "user_api.unavailable", "user_api.error"} <= set(p["examples"]))
        self.assertEqual(p["distributions"]["movie_genre"], {"Drama": 4})
        known = p["distributions"]["watch_movie_known"]
        self.assertEqual(known["known"], 100)  # movie+1 and movie+2: 2 of 40 movies, 2000 watches


class SummarizeTests(CliTests):
    def test_summarize(self):
        ref, same, bad = (self.tmp / f"{n}.json" for n in ("ref", "same", "bad"))
        for log, out in (("ref.log", ref), ("same.log", same), ("bad.log", bad)):
            self.run_cli("profile", self.tmp / log, "--out", out)
        table, rows = self.tmp / "s" / "summary.md", self.tmp / "s" / "summary.json"
        code, text = self.run_cli("summarize", "--reference", ref, same, bad, "--out", table, "--json", rows)
        self.assertEqual(code, 0)
        self.assertEqual(table.read_text(), text)
        self.assertIn("2 windows: 1 alert, 1 ok.", text)
        self.assertEqual(sorted(r["overall"] for r in json.loads(rows.read_text())), ["alert", "ok"])

        thresholds = self.tmp / "t.json"
        thresholds.write_text(json.dumps({"psi.alert": 1000, "psi.warn": 1000, "parse_failure_rate.alert": 1,
                                          "parse_failure_rate.warn": 1, "share_ratio.alert": 1e9, "share_ratio.warn": 1e9,
                                          "new_category_min_share": 1.1}))
        _, text = self.run_cli("summarize", "--reference", ref, bad, "--thresholds", thresholds)
        self.assertIn("1 windows: 1 ok.", text)


class HelperTests(unittest.TestCase):
    def test_catalog_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            plain = Path(tmp) / "ids.txt"
            plain.write_text("a+1\n\nb+2\n")
            self.assertEqual(load_catalog(str(plain)), {"a+1", "b+2"})
            csv_file = Path(tmp) / "w.csv"
            csv_file.write_text("user_id,movie_id\n1,a+1\n2,\n")
            self.assertEqual(load_catalog(str(csv_file)), {"a+1"})

    def test_sample_is_deterministic(self):
        ids = {str(i) for i in range(100)}
        self.assertEqual(sample(ids, 10, "user"), sample(set(sorted(ids, reverse=True)), 10, "user"))
        self.assertNotEqual(sample(ids, 10, "user"), sample(ids, 10, "movie"))
        self.assertEqual(len(sample(ids, 500, "user")), 100)


if __name__ == "__main__":
    unittest.main()
