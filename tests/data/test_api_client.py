"""Test the metadata API client with a fake HTTP layer, plus one real local HTTP server."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import socket
import threading
import unittest

from scripts.data.api_client import ApiError, ApiUnavailable, MetadataClient, urllib_fetch
from scripts.data.schema import SchemaError

USER = {"user_id": 1, "age": 34, "occupation": "sales/marketing", "gender": "M"}
MOVIE = {"id": "the+matrix+1999", "title": "The Matrix", "genres": [{"id": 28, "name": "Action"}], "budget": "63000000"}


class FakeFetch:
    """Returns queued (status, body) answers, or raises queued exceptions, and records URLs."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.urls = []

    def __call__(self, url, timeout):
        self.urls.append(url)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        status, body = answer
        return status, body if isinstance(body, bytes) else json.dumps(body).encode()


def client(*answers, **kwargs):
    fetch = FakeFetch(*answers)
    sleeps = []
    return MetadataClient("http://api:8085/", fetch=fetch, sleep=sleeps.append, **kwargs), fetch, sleeps


class ClientTests(unittest.TestCase):
    def test_user_ok_and_cached(self):
        api, fetch, _ = client((200, USER))
        self.assertEqual(api.get_user("1").occupation, "sales/marketing")
        self.assertEqual(api.get_user("1").age, 34)
        self.assertEqual(fetch.urls, ["http://api:8085/user/1"])
        self.assertEqual(api.stats["user.ok"], 1)
        self.assertEqual(api.stats["user.cache_hit"], 1)

    def test_movie_ok_and_url_quoting(self):
        api, fetch, _ = client((200, MOVIE), (200, {**MOVIE, "id": "what?+2000"}))
        self.assertEqual(api.get_movie("the+matrix+1999").budget, 63000000)
        api.get_movie("what?+2000")
        self.assertEqual(fetch.urls, ["http://api:8085/movie/the+matrix+1999", "http://api:8085/movie/what%3F+2000"])

    def test_not_found_is_none_and_cached(self):
        api, fetch, _ = client((400, {"message": "user not found"}), (404, {"message": "movie not found"}))
        self.assertIsNone(api.get_user("999999999"))
        self.assertIsNone(api.get_user("999999999"))
        self.assertIsNone(api.get_movie("nope+0"))
        self.assertEqual(len(fetch.urls), 2)
        self.assertEqual((api.stats["user.not_found"], api.stats["movie.not_found"]), (1, 1))

    def test_invalid_ids_are_rejected_before_any_request(self):
        api, fetch, _ = client()
        for bad in ("abc", "", "1/2"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                api.get_user(bad)
        for bad in ("", "a b", "a/b"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                api.get_movie(bad)
        self.assertEqual(fetch.urls, [])

    def test_schema_violations_raise_and_are_not_cached(self):
        api, fetch, _ = client((200, {**USER, "age": "old"}), (200, {**USER, "user_id": 2}), (200, USER))
        with self.assertRaises(SchemaError) as caught:
            api.get_user("1")
        self.assertEqual(caught.exception.violations[0].field, "age")
        with self.assertRaises(SchemaError):
            api.get_user("1")  # answer for the wrong user
        self.assertEqual(api.get_user("1").age, 34)
        self.assertEqual(api.stats["user.schema_error"], 2)

    def test_invalid_json(self):
        for body in (b"<html>oops</html>", b"\xff\xfe"):
            api, _, _ = client((200, body))
            with self.subTest(body=body), self.assertRaises(SchemaError) as caught:
                api.get_movie("a+1")
            self.assertEqual(caught.exception.violations[0].code, "invalid_json")
            self.assertEqual(api.stats["movie.schema_error"], 1)

    def test_other_client_errors(self):
        api, _, _ = client((400, {"message": "invalid userID"}), (418, [1, 2]))
        with self.assertRaisesRegex(ApiError, "invalid userID"):
            api.get_user("1")
        with self.assertRaisesRegex(ApiError, "HTTP 418"):
            api.get_user("2")
        self.assertEqual(api.stats["user.error"], 2)

    def test_retries_transient_failures(self):
        api, fetch, sleeps = client(ApiUnavailable("refused"), (200, USER), retries=1, backoff=0.5)
        self.assertEqual(api.get_user("1").age, 34)
        self.assertEqual(len(fetch.urls), 2)
        self.assertEqual(sleeps, [0.5])

        api, fetch, sleeps = client((503, b"busy"), (502, b"busy"), (200, USER), retries=2, backoff=0.1)
        self.assertEqual(api.get_user("1").age, 34)
        self.assertEqual(sleeps, [0.1, 0.2])

    def test_gives_up_after_retries(self):
        api, fetch, _ = client(ApiUnavailable("timed out"), ApiUnavailable("timed out"), retries=1)
        with self.assertRaises(ApiUnavailable):
            api.get_user("1")
        self.assertEqual(len(fetch.urls), 2)
        self.assertEqual(api.stats["user.unavailable"], 1)

        api, _, _ = client((500, b""), retries=0)
        with self.assertRaisesRegex(ApiUnavailable, "HTTP 500"):
            api.get_movie("a+1")

    def test_cache_evicts_oldest(self):
        api, fetch, _ = client((200, USER), (200, {**USER, "user_id": 2}), (200, USER), cache_size=1)
        api.get_user("1")
        api.get_user("2")
        api.get_user("1")
        self.assertEqual(len(fetch.urls), 3)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        status, body = {"/user/1": (200, USER), "/user/9": (400, {"message": "user not found"})}.get(self.path, (500, {}))
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class UrllibFetchTests(unittest.TestCase):
    """The real HTTP layer against a throwaway server on localhost."""

    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), _Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_success_and_http_errors(self):
        self.assertEqual(urllib_fetch(self.base + "/user/1", 2)[0], 200)
        status, body = urllib_fetch(self.base + "/user/9", 2)
        self.assertEqual((status, json.loads(body)), (400, {"message": "user not found"}))

    def test_end_to_end_client(self):
        api = MetadataClient(self.base, retries=0)
        self.assertEqual(api.get_user("1").gender, "M")
        self.assertIsNone(api.get_user("9"))

    def test_connection_refused(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with self.assertRaises(ApiUnavailable):
            urllib_fetch(f"http://127.0.0.1:{port}/user/1", 1)


if __name__ == "__main__":
    unittest.main()
