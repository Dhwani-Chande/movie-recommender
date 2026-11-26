import gzip
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from scripts.online_eval.evaluate import (
    Request, evaluate, gap_hours, hour_of, iter_requests, load_requests, load_watches, parse_movies, parse_ts,
    scan_requests,
)

T0 = datetime(2026, 11, 15, 12, 0, 0)
POPULAR = ("pop+1", "pop+2", "pop+3")


def at(hours):
    return T0 + timedelta(hours=hours)


def write_gz(directory, name, lines):
    path = Path(directory) / name
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return path


class ParsingTest(unittest.TestCase):
    def test_parse_ts_handles_stream_formats(self):
        self.assertEqual(parse_ts("2026-11-20T06:23:11"), datetime(2026, 11, 20, 6, 23, 11))
        self.assertEqual(parse_ts("2026-11-20T06:23"), datetime(2026, 11, 20, 6, 23))
        self.assertEqual(parse_ts("2026-11-20T06:23:11.119091641"), datetime(2026, 11, 20, 6, 23, 11, 119091))
        self.assertIsNone(parse_ts("not a time"))
        self.assertIsNone(parse_ts(""))

    def test_parse_movies_accepts_spaced_and_plain_lists(self):
        self.assertEqual(parse_movies("a+1, b+2,c+3"), ("a+1", "b+2", "c+3"))
        self.assertEqual(parse_movies(""), ())

    def test_load_requests_keeps_successes_and_counts_statuses(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write_gz(directory, "requests.csv.gz", [
                "ts,user_id,server,status,results,response_time",
                '2026-11-15T12:00:00,1,vm:8082,200,"a+1, b+2",40',
                '2026-11-15T12:00:01,2,vm:8082,0,"java.net.SocketException: Connection reset",800',
                '2026-11-15T12:00:02,3,vm:8082,200,"",40',
                'garbage,4,vm:8082,200,"a+1",40',
            ])
            requests, statuses = load_requests(path)
        self.assertEqual(requests, [Request(T0, "1", ("a+1", "b+2"))])
        self.assertEqual(statuses, {"200": 2, "0": 1, "invalid": 1})

    def test_load_watches_sorts_and_filters_users(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write_gz(directory, "watches.csv.gz", [
                "user_id,movie_id,max_minute,first_ts,last_ts",
                "1,late,10,2026-11-15T14:00:00,2026-11-15T15:00:00",
                "1,early,10,2026-11-15T13:00:00,2026-11-15T13:30:00",
                "2,other,10,2026-11-15T13:00:00,2026-11-15T13:30:00",
                "1,,10,2026-11-15T13:00:00,2026-11-15T13:30:00",
            ])
            watches = load_watches(path, users={"1"})
        self.assertEqual(watches, {"1": [(at(1), "early"), (at(2), "late")]})


class EvaluateTest(unittest.TestCase):
    def test_counts_hits_inside_the_window_only(self):
        requests = [
            Request(at(0), "hit", ("a", "b")),        # watches a after 2 h -> hit
            Request(at(0), "late", ("a", "b")),       # watches a after 30 h -> miss
            Request(at(0), "other", ("a", "b")),      # watches something else -> miss, but followed
            Request(at(0), "idle", ("a", "b")),       # watches nothing
            Request(at(0), "before", ("a", "b")),     # watched a before the request -> miss
        ]
        watches = {
            "hit": [(at(2), "a")],
            "late": [(at(30), "a")],
            "other": [(at(1), "z")],
            "before": [(at(-1), "a")],
        }
        result = evaluate(requests, watches, data_end=at(48))
        self.assertEqual(result["overall"]["requests"], 5)
        self.assertEqual(result["overall"]["hits"], 1)
        self.assertEqual(result["overall"]["followed_by_watch"], 2)
        self.assertAlmostEqual(result["overall"]["hit_rate"], 0.2)
        self.assertAlmostEqual(result["overall"]["hit_rate_given_watch"], 0.5)

    def test_requests_without_a_full_window_are_excluded(self):
        requests = [Request(at(0), "1", ("a",)), Request(at(40), "2", ("a",))]
        result = evaluate(requests, {"1": [(at(1), "a")], "2": [(at(41), "a")]}, data_end=at(48))
        self.assertEqual(result["overall"]["requests"], 1)
        self.assertEqual(result["excluded_requests"], {"window_past_data_end": 1})

    def test_requests_whose_window_overlaps_a_gap_are_excluded(self):
        requests = [
            Request(at(0), "1", ("a",)),   # window reaches the gap at hour 20 -> excluded
            Request(at(21), "2", ("a",)),  # starts after the gap -> counted
        ]
        watches = {"1": [(at(1), "a")], "2": [(at(22), "a")]}
        result = evaluate(requests, watches, data_end=at(72), missing_hours={hour_of(at(20))})
        self.assertEqual(result["overall"]["requests"], 1)
        self.assertEqual(result["overall"]["hits"], 1)
        self.assertEqual(result["excluded_requests"], {"window_overlaps_gap": 1})
        self.assertEqual(result["gap_hours"], 1)

    def test_streaming_input_matches_list_input(self):
        requests = [Request(at(0), "1", POPULAR), Request(at(1), "2", ("a",))]
        watches = {"1": [(at(2), "pop+1")]}
        from_list = evaluate(requests, watches, data_end=at(48))
        streamed = evaluate(iter(requests), watches, data_end=at(48), fallback_list=POPULAR)
        self.assertEqual(from_list["overall"], streamed["overall"])
        self.assertEqual(from_list["fallback"], streamed["fallback"])

    def test_splits_personalized_and_fallback_answers(self):
        requests = [
            Request(at(0), "1", POPULAR),
            Request(at(0), "2", POPULAR),
            Request(at(0), "3", ("niche+1", "niche+2")),
        ]
        watches = {"1": [(at(1), "pop+2")], "3": [(at(1), "niche+2")]}
        result = evaluate(requests, watches, data_end=at(48))
        self.assertEqual((result["fallback"]["requests"], result["fallback"]["hits"]), (2, 1))
        self.assertEqual((result["personalized"]["requests"], result["personalized"]["hits"]), (1, 1))
        self.assertEqual(result["fallback_list_size"], 3)

    def test_user_level_hit_rate_counts_each_user_once(self):
        requests = [
            Request(at(0), "1", ("a",)), Request(at(1), "1", ("b",)),  # second request hits
            Request(at(0), "2", ("a",)),
        ]
        watches = {"1": [(at(2), "b")]}
        result = evaluate(requests, watches, data_end=at(48))
        self.assertEqual((result["users"], result["users_with_hit"]), (2, 1))
        self.assertAlmostEqual(result["user_hit_rate"], 0.5)

    def test_window_length_is_configurable(self):
        requests = [Request(at(0), "1", ("a",))]
        watches = {"1": [(at(3), "a")]}
        self.assertEqual(evaluate(requests, watches, timedelta(hours=2), data_end=at(48))["overall"]["hits"], 0)
        self.assertEqual(evaluate(requests, watches, timedelta(hours=6), data_end=at(48))["overall"]["hits"], 1)

    def test_no_successful_requests_is_an_error(self):
        with self.assertRaises(ValueError):
            evaluate([], {})
        with self.assertRaises(ValueError):
            evaluate(iter([]), {}, data_end=at(48), fallback_list=POPULAR)


class StreamingTest(unittest.TestCase):
    LINES = [
        "ts,user_id,server,status,results,response_time",
        '2026-10-24T10:00:00,1,vm:8082,200,"old+model",40',          # before deploy
        '2026-10-25T19:00:00,2,vm:8082,200,"pop+1, pop+2",40',
        '2026-10-25T19:30:00,3,vm:8082,200,"pop+1, pop+2",40',
        '2026-10-25T21:00:00,4,vm:8082,200,"niche+1",40',
        '2026-10-25T21:00:01,5,vm:8082,0,"java.net.SocketException: Connection reset",800',
    ]

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = write_gz(directory.name, "requests.csv.gz", self.LINES)
        self.start = datetime(2026, 10, 25, 18, 45, 53)

    def test_scan_counts_without_keeping_requests(self):
        scan = scan_requests(self.path, self.start)
        self.assertEqual(scan.successful, 3)
        self.assertEqual(scan.users, {"2", "3", "4"})
        self.assertEqual(scan.fallback_list, ("pop+1", "pop+2"))
        self.assertEqual(scan.statuses, {"200": 4, "0": 1})
        self.assertEqual(scan.last_ts, datetime(2026, 10, 25, 21, 0, 1))

    def test_start_drops_requests_before_the_deploy(self):
        users = [request.user_id for request in iter_requests(self.path, self.start)]
        self.assertEqual(users, ["2", "3", "4"])
        self.assertEqual(len(list(iter_requests(self.path))), 4)

    def test_gap_hours_are_the_silent_hours_inside_the_range(self):
        scan = scan_requests(self.path)
        missing = gap_hours(scan.hours)
        # Active hours: 24th 10:00, 25th 19:00 and 21:00. The 36-hour range has 33 silent hours.
        self.assertEqual(len(missing), 33)
        self.assertIn(hour_of(datetime(2026, 10, 25, 12, 0)), missing)
        self.assertIn(hour_of(datetime(2026, 10, 25, 20, 0)), missing)
        self.assertNotIn(hour_of(datetime(2026, 10, 25, 19, 0)), missing)
        self.assertEqual(gap_hours(set()), set())


if __name__ == "__main__":
    unittest.main()
