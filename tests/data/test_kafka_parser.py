"""Test parsing of movielog4 Kafka lines, using formats copied from the real stream."""

from datetime import datetime, timezone
import unittest

from scripts.data import kafka_parser as kp
from scripts.data.ids import is_valid_movie_id, is_valid_user_id
from scripts.data.kafka_parser import (
    ParseFailure, RateEvent, RecommendationEvent, WatchEvent, iter_events, parse_line, parse_timestamp,
)

TOP20 = ", ".join(f"movie+{i}+2000" for i in range(20))
OK_REQUEST = f"2026-10-24T22:55:17.370158016,205549,recommendation request 131.193.32.34:8082, status 200, result: {TOP20}, 327 ms"
ERROR_HEAD = "2026-10-23T21:12:56.338917268,42511,recommendation request 131.193.32.34:8082, status 400, result: movie princess+mononoke+1997"
ERROR_TAIL = " not found, 355 ms"


class TimestampTests(unittest.TestCase):
    def test_all_stream_formats(self):
        utc = timezone.utc
        self.assertEqual(parse_timestamp("2026-10-14T16:19"), datetime(2026, 10, 14, 16, 19, tzinfo=utc))
        self.assertEqual(parse_timestamp("2026-10-14T16:19:09"), datetime(2026, 10, 14, 16, 19, 9, tzinfo=utc))
        self.assertEqual(parse_timestamp("2026-10-23T21:12:56.338917268"),
                         datetime(2026, 10, 23, 21, 12, 56, 338917, tzinfo=utc))
        self.assertEqual(parse_timestamp("2026-10-23T21:12:56.5").microsecond, 500000)

    def test_rejects_malformed(self):
        for text in ("", "2026-10-14", "2026-10-14 16:19:09", "2026-13-01T00:00", "2026-10-14T25:00",
                     "2026-10-14T16:19:09Z", "yesterday", "2026-10-14T16:19:09.1234567890"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_timestamp(text)


class ParseLineTests(unittest.TestCase):
    def test_watch(self):
        event = parse_line("2026-10-14T16:22:49,284590,GET /data/m/alien+1979/2.mpg\n")
        self.assertEqual(event, WatchEvent(parse_timestamp("2026-10-14T16:22:49"), "284590", "alien+1979", 2))
        self.assertEqual(event.kind, "watch")

    def test_rating_keeps_odd_movie_ids(self):
        event = parse_line("2026-10-14T16:20:10,623502,GET /rate/external+affairs+=4")
        self.assertEqual((event.movie_id, event.rating, event.kind), ("external+affairs+", 4, "rate"))
        event = parse_line("2026-10-14T16:20:10,1,GET /rate/monsters_+inc.+2001=5")
        self.assertEqual(event.movie_id, "monsters_+inc.+2001")

    def test_rating_out_of_range_still_parses(self):
        # Range is the schema's job, so the report can tell "garbage" from "implausible".
        self.assertEqual(parse_line("2026-10-14T16:20:10,1,GET /rate/x+2000=7").rating, 7)
        self.assertEqual(parse_line("2026-10-14T16:20:10,1,GET /rate/x+2000=-1").rating, -1)

    def test_successful_request(self):
        event = parse_line(OK_REQUEST)
        self.assertIsInstance(event, RecommendationEvent)
        self.assertEqual(event.status, 200)
        self.assertEqual(event.server, "131.193.32.34:8082")
        self.assertEqual(len(event.results), 20)
        self.assertEqual(event.results[0], "movie+0+2000")
        self.assertEqual(event.response_time_ms, 327.0)
        self.assertIsNone(event.error)

    def test_failed_requests(self):
        event = parse_line("2026-10-31T20:17:57.06,144307,recommendation request 131.193.32.34:8082, "
                           "status 0, result: java.net.SocketException: Connection reset, 1 ms")
        self.assertEqual((event.status, event.results, event.error), (0, (), "java.net.SocketException: Connection reset"))
        event = parse_line(ERROR_HEAD + ERROR_TAIL)
        self.assertEqual((event.status, event.error), (400, "movie princess+mononoke+1997 not found"))

    def test_request_edge_formats(self):
        self.assertEqual(parse_line("2026-10-31T20:17:57,1,recommendation request h:1, status 200, result: , 5 ms").results, ())
        self.assertEqual(parse_line("2026-10-31T20:17:57,1,recommendation request h:1, status 200, result: a,b, 5ms").results, ("a", "b"))
        self.assertEqual(parse_line("2026-10-31T20:17:57,1,recommendation request h:1, status 200, result: a, 5.5 ms").response_time_ms, 5.5)

    def test_failure_reasons(self):
        cases = {
            "": kp.EMPTY,
            "   ": kp.EMPTY,
            "% Waiting for group rebalance": kp.COLLECTOR_STATUS,
            "2026-10-14T16:22:49,284590": kp.BAD_FIELD_COUNT,
            "garbage": kp.BAD_FIELD_COUNT,
            "2026-10-14 16:22:49,1,GET /data/m/a/1.mpg": kp.BAD_TIMESTAMP,
            "2026-10-14T16:22:49,abc,GET /data/m/a/1.mpg": kp.BAD_USER_ID,
            "2026-10-14T16:22:49,-1,GET /data/m/a/1.mpg": kp.BAD_USER_ID,
            "2026-10-14T16:22:49,,GET /data/m/a/1.mpg": kp.BAD_USER_ID,
            "2026-10-14T16:22:49,1,GET /data/m/a/b/1.mpg": kp.BAD_WATCH_PATH,
            "2026-10-14T16:22:49,1,GET /data/m/a b/1.mpg": kp.BAD_MOVIE_ID,
            "2026-10-14T16:22:49,1,GET /data/m/a/x.mpg": kp.BAD_WATCH_PATH,
            "2026-10-14T16:22:49,1,GET /data/m//1.mpg": kp.BAD_WATCH_PATH,
            "2026-10-14T16:22:49,1,GET /rate/=4": kp.BAD_MOVIE_ID,
            "2026-10-14T16:22:49,1,GET /rate/a,b=4": kp.BAD_MOVIE_ID,
            "2026-10-14T16:22:49,1,GET /rate/a+2000=4.5": kp.BAD_RATING,
            "2026-10-14T16:22:49,1,GET /rate/a+2000=": kp.BAD_RATING,
            "2026-10-14T16:22:49,1,GET /rate/a+2000=five": kp.BAD_RATING,
            "2026-10-14T16:22:49,1,GET /rate/a+2000": kp.BAD_RATING,
            "2026-10-14T16:22:49,1,recommendation request h, status x, result: a, 1 ms": kp.BAD_REQUEST,
            "2026-10-14T16:22:49,1,POST /data/m/a/1.mpg": kp.UNKNOWN_ACTION,
            "2026-10-14T16:22:49,1,GET /describe/I like horror films": kp.UNKNOWN_ACTION,
            "2026-10-14T16:22:49,1,GET /data/m/" + "a" * 9000 + "/1.mpg": kp.TOO_LONG,
        }
        for line, reason in cases.items():
            with self.subTest(line=line[:60]):
                result = parse_line(line)
                self.assertIsInstance(result, ParseFailure)
                self.assertEqual(result.reason, reason)
                self.assertLessEqual(len(result.line), len(line))

    def test_never_raises_on_arbitrary_input(self):
        for line in ("\x00\x01", ",,,,", "2026-10-14T16:22:49,1,", "�" * 50, "2026-02-30T00:00,1,GET /rate/a=1"):
            with self.subTest(line=line):
                self.assertIsInstance(parse_line(line), ParseFailure)


class IterEventsTests(unittest.TestCase):
    def test_rejoins_split_request(self):
        results = list(iter_events([ERROR_HEAD + "\n", ERROR_TAIL + "\n", "2026-10-14T16:22:49,1,GET /data/m/a/1.mpg\n"]))
        self.assertEqual([r.kind for r in results], ["request", "watch"])
        self.assertEqual(results[0].error, "movie princess+mononoke+1997 not found")

    def test_head_without_continuation_is_truncated(self):
        results = list(iter_events([ERROR_HEAD, "2026-10-14T16:22:49,1,GET /data/m/a/1.mpg"]))
        self.assertEqual([r.kind for r in results], ["failure", "watch"])
        self.assertEqual(results[0].reason, kp.TRUNCATED_REQUEST)

    def test_head_at_end_of_stream_is_truncated(self):
        results = list(iter_events(["2026-10-14T16:22:49,1,GET /data/m/a/1.mpg", ERROR_HEAD]))
        self.assertEqual(results[-1].reason, kp.TRUNCATED_REQUEST)

    def test_complete_lines_and_crlf(self):
        results = list(iter_events([OK_REQUEST + "\r\n", "% kcat status\r\n", "2026-10-14T16:20:10,6,GET /rate/a+1=3\r\n"]))
        self.assertEqual([r.kind for r in results], ["request", "failure", "rate"])
        self.assertEqual(results[2].movie_id, "a+1")

    def test_orphan_continuation_is_not_an_event(self):
        results = list(iter_events([ERROR_TAIL]))
        self.assertEqual(results[0].reason, kp.BAD_FIELD_COUNT)


class IdTests(unittest.TestCase):
    def test_user_ids(self):
        self.assertTrue(is_valid_user_id("0"))
        self.assertTrue(is_valid_user_id("1" * 64))
        for bad in ("", "1" * 65, "-1", "1.0", " 1", "١", 1, None):
            with self.subTest(bad=bad):
                self.assertFalse(is_valid_user_id(bad))

    def test_movie_ids(self):
        for good in ("the+matrix+1999", "external+affairs+", "monsters_+inc.+2001", "8½+1963"):
            self.assertTrue(is_valid_movie_id(good))
        for bad in ("", "a b", "a,b", "a/b", "a\\b", "a\nb", "a\x7fb", None, 5):
            with self.subTest(bad=bad):
                self.assertFalse(is_valid_movie_id(bad))


if __name__ == "__main__":
    unittest.main()
