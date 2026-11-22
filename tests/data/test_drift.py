"""Test data-quality profiles, PSI drift detection and the report."""

from datetime import date, datetime, timezone
import unittest

from scripts.data.drift import (
    DEFAULT_THRESHOLDS, Finding, ProfileBuilder, compare, psi, psi_noise_floor, render_report, render_summary,
    summary_row, worst,
)
from scripts.data.kafka_parser import iter_events
from scripts.data.schema import MovieInfo, UserProfile

NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)


def stream(watches=1000, ratings=(1, 2, 3, 4, 5), rating_count=200, requests=200, status=200, ms=20,
           personalized=True, junk=0, bad_ratings=0, extra=()):
    """Synthetic Kafka lines with controllable mix and values."""
    out = []
    for i in range(watches):
        out.append(f"2026-11-01T10:{i % 60:02d}:00,{i % 400},GET /data/m/movie+{i % 50}/{i % 130}.mpg")
    for i in range(rating_count):
        out.append(f"2026-11-01T11:00:{i % 60:02d},{i},GET /rate/movie+{i % 50}={ratings[i % len(ratings)]}")
    for i in range(requests):
        result = f"movie+{i}+1, movie+{i}+2" if personalized else "top+1, top+2"
        out.append(f"2026-11-01T12:00:00.5,{i},recommendation request h:8082, status {status}, result: {result}, {ms} ms")
    out += ["corrupted line"] * junk
    out += [f"2026-11-01T11:00:00,{i},GET /rate/movie+1=9" for i in range(bad_ratings)]
    return out + list(extra)


def profile(lines, users=(), movies=(), known=None, outcomes=()):
    builder = ProfileBuilder(known_movies=known, now=NOW).add_all(iter_events(lines))
    for user in users:
        builder.add_user(user)
    for movie in movies:
        builder.add_movie(movie)
    for kind, outcome in outcomes:
        builder.add_api_outcome(kind, outcome)
    return builder.build(source="test")


def by_metric(findings, check=None):
    return {f.metric: f for f in findings if check is None or f.check == check}


class PsiTests(unittest.TestCase):
    def test_identical_is_zero(self):
        self.assertAlmostEqual(psi({"a": 50, "b": 50}, {"a": 500, "b": 500}), 0.0)

    def test_grows_with_shift(self):
        small = psi({"a": 50, "b": 50}, {"a": 55, "b": 45})
        large = psi({"a": 50, "b": 50}, {"a": 90, "b": 10})
        self.assertLess(small, DEFAULT_THRESHOLDS["psi.warn"])
        self.assertGreater(large, DEFAULT_THRESHOLDS["psi.alert"])

    def test_noise_floor(self):
        self.assertAlmostEqual(psi_noise_floor(16, 200, 100), 15 * 0.015)
        self.assertEqual(psi_noise_floor(1, 10, 10), 0)

    def test_noise_floor_matches_simulation(self):
        import random
        rng = random.Random(0)
        cats = [str(i) for i in range(16)]
        def draw(n):
            out = {}
            for c in rng.choices(cats, k=n):
                out[c] = out.get(c, 0) + 1
            return out
        mean = sum(psi(draw(200), draw(100)) for _ in range(300)) / 300
        self.assertLess(abs(mean - psi_noise_floor(16, 200, 100)), 0.05)

    def test_disjoint_categories_are_finite(self):
        self.assertGreater(psi({"a": 100}, {"b": 100}), 1)


class ProfileTests(unittest.TestCase):
    def test_counts_and_distributions(self):
        lines = stream(watches=10, rating_count=5, requests=4, junk=2, bad_ratings=1,
                       extra=["% Waiting for group rebalance", "2026-11-01T12:00:00,9,recommendation request h:8082, "
                              "status 200, result: a, 900 ms"])
        p = profile(lines, known={"movie+1"})
        c, d = p["counts"], p["distributions"]
        self.assertEqual(c["lines"], len(lines))
        self.assertEqual((c["failures"], c["data_failures"]), (3, 2))  # kcat chatter is not a data failure
        self.assertEqual(c["violating_events"], 1)
        self.assertEqual(d["violation"], {"rate.rating.out_of_range": 1})
        self.assertEqual(sum(d["rating"].values()), 5)  # the invalid rating is not in the histogram
        self.assertEqual(d["event_kind"], {"watch": 10, "rate": 6, "request": 5, "failure": 2})
        self.assertEqual(d["watch_movie_known"], {"known": 1, "unknown": 9})
        self.assertEqual((c["requests"], c["requests_ok"], c["requests_over_budget"]), (5, 5, 1))
        self.assertEqual(c["distinct_result_lists"], 5)
        self.assertEqual(c["most_common_list_count"], 1)
        self.assertEqual(d["response_time"], {"<50": 4, "800+": 1})
        self.assertEqual(p["examples"]["bad_field_count"], ["corrupted line", "corrupted line"])
        self.assertEqual(p["examples"]["rate.rating.out_of_range"], ["user 0 at 2026-11-01T11:00:00: rating: out_of_range (9)"])
        self.assertEqual(c["violating_events.rate"], 1)
        self.assertEqual(p["meta"]["first_event"], "2026-11-01T10:00:00+00:00")
        self.assertEqual(p["meta"]["last_event"], "2026-11-01T12:00:00.500000+00:00")

    def test_api_samples(self):
        users = [UserProfile("1", 17, "K-12 student", "F", (("self_description", "x"),)), UserProfile("2", 60, "retired", "M")]
        movies = [MovieInfo("a", "A", ("Drama", "Comedy"), release_date=date(1999, 1, 1)), MovieInfo("b", "B", ())]
        d = profile([], users, movies)["distributions"]
        self.assertEqual(d["user_age"], {"<18": 1, "56+": 1})
        self.assertEqual(d["user_extra_field"], {"self_description": 1})
        self.assertEqual(d["movie_genre"], {"(none)": 1, "Comedy": 1, "Drama": 1})
        self.assertEqual(d["movie_decade"], {"1990s": 1, "unknown": 1})
        self.assertEqual(d["api_outcome"], {"movie.ok": 2, "user.ok": 2})

    def test_examples_are_capped(self):
        p = profile(["junk"] * 10)
        self.assertEqual(len(p["examples"]["bad_field_count"]), 3)


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.reference = profile(stream())

    def test_same_distribution_is_clean(self):
        findings = compare(self.reference, profile(stream()))
        self.assertEqual(worst(findings), "ok", [f for f in findings if f.severity != "ok"])

    def test_corrupted_stream_alerts(self):
        findings = by_metric(compare(self.reference, profile(stream(junk=50, bad_ratings=30))), "schema")
        self.assertEqual(findings["parse_failure_rate"].severity, "alert")
        self.assertIn("bad_field_count=50", findings["parse_failure_rate"].message)
        self.assertEqual(findings["violation_rate[rate]"].severity, "alert")
        self.assertIn("rate.rating.out_of_range=30", findings["violation_rate[rate]"].message)
        self.assertEqual(findings["violation_rate[watch]"].severity, "ok")

    def test_rating_drift_alerts(self):
        drifted = profile(stream(ratings=(1, 1, 1, 1, 2)))
        findings = by_metric(compare(self.reference, drifted), "drift")
        self.assertEqual(findings["rating"].severity, "alert")
        self.assertEqual(findings["watch_minute"].severity, "ok")

    def test_rare_category_shift_is_caught_even_when_psi_is_small(self):
        reference = profile(stream(watches=20000, rating_count=40))
        current = profile(stream(watches=20000, rating_count=600))  # rating share x14.6
        findings = compare(reference, current)
        self.assertEqual(by_metric(findings, "drift")["event_kind"].severity, "ok")
        shift = by_metric(findings, "shift")["event_kind[rate]"]
        self.assertEqual(shift.severity, "alert")
        self.assertGreater(shift.value, 10)

    def test_new_and_vanished_categories(self):
        current = profile(stream(status=500))
        findings = compare(self.reference, current)
        shifts = by_metric(findings, "shift")
        self.assertEqual(shifts["request_status[500]"].severity, "warn")
        self.assertEqual(shifts["request_status[200]"].severity, "alert")  # gone entirely
        self.assertEqual(by_metric(findings, "schema")["request_success_rate"].severity, "alert")

    def test_tiny_new_category_is_ignored(self):
        current = profile(stream(extra=["2026-11-01T12:00:00,1,recommendation request h:8082, status 502, result: x, 1 ms"]))
        self.assertNotIn("request_status[502]", by_metric(compare(self.reference, current), "shift"))

    def test_personalization_follows_the_m1_definition(self):
        # 70% get the same fallback list, 30% share one other list: few distinct lists, but 30% personalized
        lines = [f"2026-11-01T12:00:00,{i},recommendation request h:8082, status 200, result: "
                 + ("top+1, top+2" if i % 10 < 7 else "mine+1, mine+2") + ", 20 ms" for i in range(200)]
        finding = by_metric(compare(self.reference, profile(lines)))["personalization_rate"]
        self.assertEqual((finding.severity, finding.value), ("ok", 0.3))
        self.assertIn("2 distinct lists in 200 answers", finding.message)

    def test_old_profiles_without_list_counts_are_skipped(self):
        old = profile(stream())
        del old["counts"]["most_common_list_count"]
        self.assertEqual(by_metric(compare(self.reference, old))["personalization_rate"].severity, "skipped")

    def test_latency_and_personalization(self):
        findings = by_metric(compare(self.reference, profile(stream(ms=950, personalized=False))), "schema")
        self.assertEqual(findings["over_latency_budget_rate"].severity, "alert")
        self.assertEqual(findings["personalization_rate"].severity, "warn")
        self.assertEqual(by_metric(compare(self.reference, profile(stream())))["personalization_rate"].severity, "ok")

    def test_api_outcomes(self):
        current = profile(stream(), outcomes=[("user", "ok")] * 90 + [("user", "schema_error")] * 10
                          + [("movie", "ok")] * 50 + [("movie", "unavailable")] * 50)
        findings = [f for f in compare(self.reference, current) if f.metric.startswith("api_")]
        severities = {(f.metric, f.message.split()[0]): f.severity for f in findings}
        self.assertEqual(severities[("api_schema_error_rate", "/user")], "alert")
        self.assertEqual(severities[("api_unavailable_rate", "/movie")], "alert")
        self.assertEqual(severities[("api_schema_error_rate", "/movie")], "ok")

    def test_small_samples_of_many_categories_do_not_alert(self):
        jobs = [f"job{i}" for i in range(16)]
        reference = profile([], users=[UserProfile(str(i), 30, jobs[i % 16], "M") for i in range(200)])
        current = profile([], users=[UserProfile(str(i), 30, jobs[(i * 7) % 16], "M") for i in range(100)])
        # same distribution, different draw: raw PSI is noisy, the floor absorbs it
        finding = by_metric(compare(reference, current), "drift")["user_occupation"]
        self.assertEqual(finding.severity, "ok")
        self.assertIn("noise floor 0.225", finding.message)

    def test_small_windows_are_skipped_not_judged(self):
        tiny = profile(stream(watches=10, rating_count=3, requests=0))
        findings = compare(self.reference, tiny)
        self.assertEqual(by_metric(findings, "drift")["rating"].severity, "skipped")
        self.assertEqual(by_metric(findings, "schema")["request_success_rate"].severity, "skipped")

    def test_thresholds_can_be_overridden(self):
        current = profile(stream(junk=2))
        self.assertEqual(by_metric(compare(self.reference, current))["parse_failure_rate"].severity, "warn")
        relaxed = compare(self.reference, current, {"parse_failure_rate.warn": 0.5, "parse_failure_rate.alert": 0.9})
        self.assertEqual(by_metric(relaxed)["parse_failure_rate"].severity, "ok")

    def test_findings_sorted_worst_first(self):
        findings = compare(self.reference, profile(stream(junk=50)))
        order = [f.severity for f in findings]
        self.assertEqual(order[0], "alert")
        self.assertEqual(order, sorted(order, key=["alert", "warn", "ok", "skipped"].index))


class ReportTests(unittest.TestCase):
    def test_report_lists_findings_and_examples(self):
        reference = profile(stream())
        current = profile(stream(junk=50, extra=["2026-11-01T10:00:00,1,GET /rate/a|b"]))
        text = render_report(compare(reference, current), reference, current)
        self.assertIn("Overall: **ALERT**", text)
        self.assertIn("| alert | schema | `parse_failure_rate` |", text)
        self.assertIn("a\\|b", text)  # pipes in raw lines cannot break the table
        self.assertIn("## Examples of rejected input", text)

    def test_worst(self):
        self.assertEqual(worst([]), "ok")
        self.assertEqual(worst([Finding("x", "m", "skipped", None, "", ""), Finding("x", "m", "warn", 1, "", "")]), "warn")


class SummaryTests(unittest.TestCase):
    def test_rows_and_table(self):
        reference = profile(stream())
        clean = summary_row(reference, profile(stream()))
        self.assertEqual((clean["overall"], clean["flagged"], clean["request_success_rate"]), ("ok", [], 1.0))
        self.assertEqual(clean["lines"], 1400)
        bad = summary_row(reference, profile(stream(ratings=(1,), junk=50, bad_ratings=30)))
        self.assertEqual(bad["overall"], "alert")
        self.assertEqual(bad["max_psi_metric"], "rating")
        self.assertGreater(bad["max_violation_rate"], 0.1)
        self.assertIn("parse_failure_rate (alert)", bad["flagged"])

        empty = summary_row(reference, profile([]))
        self.assertIsNone(empty["max_psi"])

        text = render_summary([bad, clean, empty])
        self.assertIn("3 windows: 1 alert, 1 ok, 1 skipped.", text)
        rows = [line for line in text.splitlines() if line.startswith("| 2026") or line.startswith("| ?")]
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[0].startswith("| ?"))  # windows sorted by start; unknown first
        self.assertIn("| 100.0% |", rows[1])


if __name__ == "__main__":
    unittest.main()
