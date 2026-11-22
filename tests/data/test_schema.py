"""Test schema checks for Kafka events, the metadata API payloads and /recommend answers."""

import copy
from datetime import date, datetime, timedelta, timezone
import math
import unittest

from scripts.data.kafka_parser import RateEvent, RecommendationEvent, WatchEvent
from scripts.data.schema import (
    MAX_RECOMMENDATIONS, SchemaError, Violation, check_event, check_movie_payload, check_recommend_user_id,
    check_recommendation_body, check_recommendation_list, check_user_payload, parse_movie, parse_user,
)

NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)
T = datetime(2026, 11, 1, tzinfo=timezone.utc)

# Copied from the live API on 2026-11-22.
USER = {"user_id": 1, "age": 34, "occupation": "sales/marketing", "gender": "M"}
MATRIX = {
    "id": "the+matrix+1999", "tmdb_id": 603, "imdb_id": "tt0133093", "title": "The Matrix",
    "original_title": "The Matrix", "adult": "False", "belongs_to_collection": {"id": 2344, "name": "The Matrix Collection"},
    "budget": "63000000", "genres": [{"id": 28, "name": "Action"}, {"id": 878, "name": "Science Fiction"}],
    "homepage": "http://www.warnerbros.com/matrix", "original_language": "en", "overview": "...",
    "popularity": "33.366332", "release_date": "1999-03-30", "revenue": "463517383", "runtime": 136,
    "status": "Released", "vote_average": "7.9", "vote_count": "9079",
}
SPARSE = {  # how the API describes a movie it knows little about
    "id": "external+affairs+", "tmdb_id": 287831, "imdb_id": "tt0218966", "title": "External Affairs",
    "adult": "False", "budget": "0", "genres": [], "homepage": "null", "original_language": "en",
    "popularity": "0.0", "release_date": "null", "revenue": "0", "runtime": 0, "vote_average": "0.0", "vote_count": "0",
}


def codes(violations):
    return {(v.field, v.code) for v in violations}


class EventTests(unittest.TestCase):
    def test_valid_events(self):
        self.assertEqual(check_event(WatchEvent(T, "1", "a", 0), NOW), [])
        self.assertEqual(check_event(WatchEvent(T, "1", "a", 1440), NOW), [])
        for rating in range(1, 6):
            self.assertEqual(check_event(RateEvent(T, "1", "a", rating), NOW), [])
        self.assertEqual(check_event(RecommendationEvent(T, "1", "h", 200, ("a", "b"), None, 10.0), NOW), [])
        self.assertEqual(check_event(RecommendationEvent(T, "1", "h", 0, (), "reset", 1.0), NOW), [])

    def test_out_of_range_values(self):
        self.assertEqual(codes(check_event(RateEvent(T, "1", "a", 0), NOW)), {("rating", "out_of_range")})
        self.assertEqual(codes(check_event(RateEvent(T, "1", "a", 6), NOW)), {("rating", "out_of_range")})
        self.assertEqual(codes(check_event(WatchEvent(T, "1", "a", 1441), NOW)), {("minute", "out_of_range")})
        self.assertEqual(codes(check_event(WatchEvent(T, "1", "a", -1), NOW)), {("minute", "out_of_range")})
        bad = RecommendationEvent(T, "1", "h", 700, (), None, -1.0)
        self.assertEqual(codes(check_event(bad, NOW)), {("status", "out_of_range"), ("response_time", "out_of_range")})

    def test_timestamps(self):
        self.assertEqual(check_event(WatchEvent(NOW + timedelta(hours=23), "1", "a", 1), NOW), [])
        for when in (NOW + timedelta(days=2), datetime(2025, 12, 31, tzinfo=timezone.utc)):
            with self.subTest(when=when):
                self.assertEqual(codes(check_event(WatchEvent(when, "1", "a", 1), NOW)), {("timestamp", "out_of_range")})

    def test_default_now(self):
        self.assertEqual(check_event(WatchEvent(T, "1", "a", 1)), [])

    def test_successful_request_must_carry_a_valid_list(self):
        event = RecommendationEvent(T, "1", "h", 200, ("a", "a"), None, 10.0)
        self.assertEqual(codes(check_event(event, NOW)), {("results", "duplicates")})


class RecommendationTests(unittest.TestCase):
    def test_lists(self):
        twenty = [f"m+{i}" for i in range(MAX_RECOMMENDATIONS)]
        self.assertEqual(check_recommendation_list(twenty), [])
        self.assertEqual(codes(check_recommendation_list([])), {("results", "empty")})
        self.assertEqual(codes(check_recommendation_list(twenty + ["m+x"])), {("results", "too_many")})
        self.assertEqual(codes(check_recommendation_list(["a", "a"])), {("results", "duplicates")})
        self.assertEqual(codes(check_recommendation_list(["a", "b c"])), {("results", "bad_movie_id")})
        self.assertEqual(codes(check_recommendation_list(["a", "b"], limit=1)), {("results", "too_many")})

    def test_http_body(self):
        self.assertEqual(check_recommendation_body("a+1999,b+2000"), [])
        self.assertEqual(codes(check_recommendation_body("a+1999,b+2000\n")), {("body", "multiple_lines")})
        self.assertEqual(codes(check_recommendation_body("a\r\nb")), {("body", "multiple_lines")})
        self.assertEqual(codes(check_recommendation_body("a, b")), {("body", "whitespace")})
        self.assertEqual(codes(check_recommendation_body(" a")), {("body", "whitespace")})
        self.assertEqual(codes(check_recommendation_body("")), {("results", "empty")})
        self.assertEqual(codes(check_recommendation_body("a,,b")), {("results", "bad_movie_id")})

    def test_user_id_input(self):
        self.assertEqual(check_recommend_user_id("12"), [])
        for bad in ("", "abc", "1;DROP", "1" * 65, "../etc"):
            with self.subTest(bad=bad):
                self.assertEqual(codes(check_recommend_user_id(bad)), {("user_id", "invalid")})


class UserTests(unittest.TestCase):
    def test_real_payload(self):
        self.assertEqual(check_user_payload(USER, "1"), [])
        user = parse_user(USER, "1")
        self.assertEqual((user.user_id, user.age, user.occupation, user.gender, user.extra), ("1", 34, "sales/marketing", "M", ()))

    def test_numeric_strings_and_unknown_fields(self):
        payload = {**USER, "user_id": "1", "age": "34", "self_description": "I love horror"}
        user = parse_user(payload)
        self.assertEqual((user.user_id, user.age), ("1", 34))
        self.assertEqual(user.extra, (("self_description", "I love horror"),))

    def test_violations(self):
        cases = [
            ([], {("payload", "not_an_object")}),
            ({"user_id": 1}, {("age", "missing"), ("occupation", "missing"), ("gender", "missing")}),
            ({**USER, "age": "null"}, {("age", "missing")}),
            ({**USER, "age": "abc"}, {("age", "bad_type")}),
            ({**USER, "age": True}, {("age", "bad_type")}),
            ({**USER, "age": 34.5}, {("age", "bad_type")}),
            ({**USER, "age": 0}, {("age", "out_of_range")}),
            ({**USER, "age": 121}, {("age", "out_of_range")}),
            ({**USER, "age": float("nan")}, {("age", "bad_type")}),
            ({**USER, "gender": "X"}, {("gender", "unexpected_value")}),
            ({**USER, "gender": ["M"]}, {("gender", "unexpected_value")}),
            ({**USER, "occupation": 7}, {("occupation", "bad_type")}),
            ({**USER, "occupation": " "}, {("occupation", "missing")}),
            ({**USER, "user_id": "x"}, {("user_id", "bad_type")}),
            ({**USER, "user_id": -3}, {("user_id", "bad_type")}),
            ({**USER, "user_id": {"id": 1}}, {("user_id", "bad_type")}),
        ]
        for payload, expected in cases:
            with self.subTest(payload=payload):
                self.assertEqual(codes(check_user_payload(payload)), expected)

    def test_mismatched_id_is_rejected(self):
        with self.assertRaises(SchemaError) as caught:
            parse_user(USER, "2")
        self.assertEqual(caught.exception.source, "user")
        self.assertEqual(codes(caught.exception.violations), {("user_id", "mismatch")})
        self.assertIn("user_id: mismatch", str(caught.exception))


class MovieTests(unittest.TestCase):
    def test_real_payload_is_coerced(self):
        movie = parse_movie(MATRIX, "the+matrix+1999")
        self.assertEqual(movie.genres, ("Action", "Science Fiction"))
        self.assertEqual((movie.budget, movie.revenue, movie.runtime, movie.vote_count), (63000000, 463517383, 136, 9079))
        self.assertTrue(math.isclose(movie.vote_average, 7.9))
        self.assertEqual((movie.adult, movie.release_date, movie.imdb_id, movie.original_language),
                         (False, date(1999, 3, 30), "tt0133093", "en"))

    def test_null_strings_become_none(self):
        movie = parse_movie(SPARSE)
        self.assertEqual((movie.genres, movie.release_date, movie.budget), ((), None, 0))
        movie = parse_movie({"id": "x+1", "title": "X", "genres": [], "imdb_id": "null", "budget": None, "adult": True})
        self.assertEqual((movie.imdb_id, movie.budget, movie.adult, movie.original_language), (None, None, True, None))

    def test_violations(self):
        cases = [
            ("not json object", {("payload", "not_an_object")}),
            ({**MATRIX, "id": None}, {("id", "missing")}),
            ({**MATRIX, "id": "a b"}, {("id", "bad_type")}),
            ({**MATRIX, "title": "null"}, {("title", "missing")}),
            ({**MATRIX, "title": 5}, {("title", "bad_type")}),
            ({k: v for k, v in MATRIX.items() if k != "genres"}, {("genres", "missing")}),
            ({**MATRIX, "genres": "Action"}, {("genres", "bad_type")}),
            ({**MATRIX, "genres": [{"id": 1}]}, {("genres", "bad_type")}),
            ({**MATRIX, "genres": ["Action"]}, {("genres", "bad_type")}),
            ({**MATRIX, "budget": "-5"}, {("budget", "out_of_range")}),
            ({**MATRIX, "vote_average": "11"}, {("vote_average", "out_of_range")}),
            ({**MATRIX, "runtime": "abc"}, {("runtime", "bad_type")}),
            ({**MATRIX, "runtime": 99999}, {("runtime", "out_of_range")}),
            ({**MATRIX, "runtime": "1.5"}, {("runtime", "bad_type")}),
            ({**MATRIX, "revenue": False}, {("revenue", "bad_type")}),
            ({**MATRIX, "popularity": "inf"}, {("popularity", "bad_type")}),
            ({**MATRIX, "popularity": [1]}, {("popularity", "bad_type")}),
            ({**MATRIX, "adult": "maybe"}, {("adult", "bad_type")}),
            ({**MATRIX, "release_date": "1999-13-01"}, {("release_date", "bad_type")}),
            ({**MATRIX, "release_date": 1999}, {("release_date", "bad_type")}),
        ]
        for payload, expected in cases:
            with self.subTest(payload=str(payload)[:80]):
                self.assertEqual(codes(check_movie_payload(payload)), expected)

    def test_mismatched_id_is_rejected(self):
        self.assertEqual(codes(check_movie_payload(MATRIX, "alien+1979")), {("id", "mismatch")})
        with self.assertRaises(SchemaError):
            parse_movie(MATRIX, "alien+1979")

    def test_input_is_not_modified(self):
        payload = copy.deepcopy(MATRIX)
        parse_movie(payload)
        self.assertEqual(payload, MATRIX)

    def test_violation_text(self):
        self.assertEqual(str(Violation("age", "out_of_range", "200")), "age: out_of_range (200)")
        self.assertEqual(str(Violation("age", "missing")), "age: missing")


if __name__ == "__main__":
    unittest.main()
