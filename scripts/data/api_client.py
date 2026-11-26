"""Client for the course's user and movie metadata API (``localhost:8085`` via SSH tunnel).

    client = MetadataClient()
    client.get_user("1")             -> UserProfile(user_id="1", age=34, ...) or None
    client.get_movie("the+matrix+1999") -> MovieInfo(title="The Matrix", genres=(...)) or None

``None`` means the API answered "not found". Network failures, timeouts and
5xx answers are retried, then raise ``ApiUnavailable``. Answers that do not
match the schema raise ``SchemaError`` (see ``scripts.data.schema``) instead of
leaking bad values into the pipeline or the service.

Pass ``fetch=`` to replace the HTTP layer, which is how the tests run offline.
"""

from __future__ import annotations

from collections import Counter, OrderedDict
import json
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request

from scripts.data.ids import is_valid_movie_id, is_valid_user_id
from scripts.data.schema import MovieInfo, SchemaError, UserProfile, Violation, parse_movie, parse_user

DEFAULT_BASE_URL = "http://localhost:8085"
MAX_BODY_BYTES = 1 << 20

Fetch = Callable[[str, float], "tuple[int, bytes]"]


class ApiError(RuntimeError):
    """The API answered, but not in a way we can use."""


class ApiUnavailable(ApiError):
    """The API could not be reached (connection refused, timeout, 5xx)."""


def urllib_fetch(url: str, timeout: float) -> tuple[int, bytes]:
    """GET ``url`` and return (status, body). Raises ApiUnavailable on network errors."""
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(MAX_BODY_BYTES)
    except urllib.error.HTTPError as error:
        return error.code, error.read(MAX_BODY_BYTES)
    except (urllib.error.URLError, OSError) as error:  # includes timeouts
        raise ApiUnavailable(f"{url}: {error}") from error


class MetadataClient:
    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 2.0,
        retries: int = 1,
        backoff: float = 0.2,
        cache_size: int = 50_000,
        fetch: Fetch | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self.cache_size = cache_size
        self._fetch = fetch or urllib_fetch
        self._sleep = sleep
        self._cache: OrderedDict[tuple[str, str], Any] = OrderedDict()
        self.stats: Counter[str] = Counter()  # e.g. "user.ok", "movie.schema_error"

    def get_user(self, user_id: str) -> UserProfile | None:
        if not is_valid_user_id(user_id):
            raise ValueError(f"invalid user ID: {user_id!r}")
        return self._get("user", user_id, f"/user/{user_id}", parse_user)

    def get_movie(self, movie_id: str) -> MovieInfo | None:
        if not is_valid_movie_id(movie_id):
            raise ValueError(f"invalid movie ID: {movie_id!r}")
        return self._get("movie", movie_id, "/movie/" + urllib.parse.quote(movie_id, safe="+"), parse_movie)

    def _get(self, kind: str, key: str, path: str, parse: Callable[[Any, str], Any]) -> Any:
        cache_key = (kind, key)
        if cache_key in self._cache:
            self._cache.move_to_end(cache_key)
            self.stats[f"{kind}.cache_hit"] += 1
            return self._cache[cache_key]
        try:
            status, body = self._request(self.base_url + path)
        except ApiUnavailable:
            self.stats[f"{kind}.unavailable"] += 1
            raise
        try:
            payload = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.stats[f"{kind}.schema_error"] += 1
            raise SchemaError(kind, [Violation("body", "invalid_json", body[:80].decode("utf-8", "replace"))])

        if status == 200:
            try:
                result = parse(payload, key)
            except SchemaError:
                self.stats[f"{kind}.schema_error"] += 1
                raise
            self.stats[f"{kind}.ok"] += 1
        elif status in (400, 404) and "not found" in str(_message(payload)).lower():
            result = None
            self.stats[f"{kind}.not_found"] += 1
        else:
            self.stats[f"{kind}.error"] += 1
            raise ApiError(f"{path}: HTTP {status}: {_message(payload)}")

        self._cache[cache_key] = result
        if len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)
        return result

    def _request(self, url: str) -> tuple[int, bytes]:
        for attempt in range(self.retries + 1):
            try:
                status, body = self._fetch(url, self.timeout)
            except ApiUnavailable:
                if attempt == self.retries:
                    raise
            else:
                if status < 500:
                    return status, body
                if attempt == self.retries:
                    raise ApiUnavailable(f"{url}: HTTP {status}")
            self._sleep(self.backoff * (attempt + 1))
        raise AssertionError("unreachable")  # pragma: no cover


def _message(payload: Any) -> Any:
    return payload.get("message", payload) if isinstance(payload, dict) else payload
