"""Parse movielog4 Kafka messages into typed events.

Every message is ``<timestamp>,<user_id>,<action>``. Three actions exist:

    2026-10-14T16:22:49,284590,GET /data/m/alien+1979/2.mpg          watch (minute 2)
    2026-10-14T16:23:11,671093,GET /rate/the+matrix+1999=4           rating
    2026-10-23T21:12:56.338917268,42511,recommendation request 131.193.32.34:8082,
        status 200, result: a+2001, b+2002, 327 ms                   our API's telemetry

This module only decides whether a line is *well formed* and converts it to a
typed event. Whether the values are *plausible* (a rating of 7, a timestamp in
2031) is checked separately in ``scripts.data.schema`` so the two kinds of
problem are counted apart.

Quirks of the real stream handled here:
  * timestamps come with minutes only, whole seconds, or nanoseconds;
  * when the grader's error message contains a newline, a request line is split
    in two (``... result: movie x+2001`` then `` not found, 355 ms``), and
    ``iter_events`` rejoins them;
  * kcat writes status lines starting with ``%`` into the same output.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re
from typing import ClassVar, Iterable, Iterator, Union

from scripts.data.ids import is_valid_movie_id, is_valid_user_id

MAX_LINE_LENGTH = 8192

_TIMESTAMP_RE = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,9}))?)?"
)
_WATCH_RE = re.compile(r"GET /data/m/([^/]+)/(\d+)\.mpg")
_RATE_RE = re.compile(r"GET /rate/(.*)=([^=]*)")
_REQUEST_PREFIX = "recommendation request "
_REQUEST_RE = re.compile(
    r"recommendation request (?P<server>[^\s,]+), status (?P<status>\d{1,3}), "
    r"result: (?P<result>.*), (?P<ms>\d+(?:\.\d+)?) ?ms"
)
_REQUEST_TAIL_RE = re.compile(r", \d+(?:\.\d+)? ?ms$")
_CONTINUATION_RE = re.compile(r" [^,]*, \d+(?:\.\d+)? ?ms")

# Reasons a line can fail to parse. Stable strings: reports and drift profiles count them.
EMPTY = "empty"
TOO_LONG = "too_long"
COLLECTOR_STATUS = "collector_status"
BAD_FIELD_COUNT = "bad_field_count"
BAD_TIMESTAMP = "bad_timestamp"
BAD_USER_ID = "bad_user_id"
BAD_WATCH_PATH = "bad_watch_path"
BAD_MOVIE_ID = "bad_movie_id"
BAD_RATING = "bad_rating"
BAD_REQUEST = "bad_request"
TRUNCATED_REQUEST = "truncated_request"
UNKNOWN_ACTION = "unknown_action"


@dataclass(frozen=True)
class WatchEvent:
    timestamp: datetime
    user_id: str
    movie_id: str
    minute: int
    kind: ClassVar[str] = "watch"


@dataclass(frozen=True)
class RateEvent:
    timestamp: datetime
    user_id: str
    movie_id: str
    rating: int
    kind: ClassVar[str] = "rate"


@dataclass(frozen=True)
class RecommendationEvent:
    """The simulator's record of one call to our /recommend endpoint."""

    timestamp: datetime
    user_id: str
    server: str
    status: int
    results: tuple[str, ...]  # movie IDs we returned; empty unless status is 200
    error: str | None  # the grader's message when status is not 200
    response_time_ms: float
    kind: ClassVar[str] = "request"


@dataclass(frozen=True)
class ParseFailure:
    reason: str
    line: str
    kind: ClassVar[str] = "failure"


Event = Union[WatchEvent, RateEvent, RecommendationEvent]
ParseResult = Union[WatchEvent, RateEvent, RecommendationEvent, ParseFailure]


def parse_timestamp(text: str) -> datetime:
    """Parse any of the stream's timestamp formats as UTC.

    ``2026-10-14T16:19``, ``2026-10-14T16:19:09`` and
    ``2026-10-23T21:12:56.338917268`` are all accepted; nanoseconds are
    truncated to microseconds. Raises ValueError otherwise.
    """
    match = _TIMESTAMP_RE.fullmatch(text)
    if match is None:
        raise ValueError(f"unrecognized timestamp: {text!r}")
    year, month, day, hour, minute, second, fraction = match.groups()
    micro = int((fraction or "0").ljust(6, "0")[:6])
    return datetime(
        int(year), int(month), int(day), int(hour), int(minute), int(second or 0), micro,
        tzinfo=timezone.utc,
    )


def parse_line(line: str) -> ParseResult:
    """Parse one complete Kafka message. Never raises: bad input gives a ParseFailure."""
    line = line.rstrip("\r\n")
    if not line.strip():
        return ParseFailure(EMPTY, line)
    if len(line) > MAX_LINE_LENGTH:
        return ParseFailure(TOO_LONG, line[:200])
    if line.startswith("%"):
        return ParseFailure(COLLECTOR_STATUS, line)
    parts = line.split(",", 2)
    if len(parts) != 3:
        return ParseFailure(BAD_FIELD_COUNT, line)
    ts_text, user_id, action = parts
    try:
        timestamp = parse_timestamp(ts_text)
    except ValueError:
        return ParseFailure(BAD_TIMESTAMP, line)
    if not is_valid_user_id(user_id):
        return ParseFailure(BAD_USER_ID, line)

    if action.startswith("GET /data/m/"):
        match = _WATCH_RE.fullmatch(action)
        if match is None:
            return ParseFailure(BAD_WATCH_PATH, line)
        if not is_valid_movie_id(match.group(1)):
            return ParseFailure(BAD_MOVIE_ID, line)
        return WatchEvent(timestamp, user_id, match.group(1), int(match.group(2)))

    if action.startswith("GET /rate/"):
        match = _RATE_RE.fullmatch(action)
        if match is None:
            return ParseFailure(BAD_RATING, line)
        if not is_valid_movie_id(match.group(1)):
            return ParseFailure(BAD_MOVIE_ID, line)
        if re.fullmatch(r"-?\d{1,3}", match.group(2)) is None:
            return ParseFailure(BAD_RATING, line)
        return RateEvent(timestamp, user_id, match.group(1), int(match.group(2)))

    if action.startswith(_REQUEST_PREFIX):
        match = _REQUEST_RE.fullmatch(action)
        if match is None:
            return ParseFailure(BAD_REQUEST, line)
        status = int(match.group("status"))
        result = match.group("result")
        if status == 200:
            results = tuple(item.strip() for item in result.split(",")) if result.strip() else ()
            error = None
        else:
            results, error = (), result.strip()
        return RecommendationEvent(
            timestamp, user_id, match.group("server"), status, results, error, float(match.group("ms"))
        )

    return ParseFailure(UNKNOWN_ACTION, line)


def _is_request_head(line: str) -> bool:
    """A request line whose ``, <n> ms`` tail was pushed onto the next line."""
    return _REQUEST_PREFIX in line and _REQUEST_TAIL_RE.search(line) is None


def iter_events(lines: Iterable[str]) -> Iterator[ParseResult]:
    """Parse a stream of lines, rejoining request lines that were split in two."""
    pending: str | None = None
    for raw in lines:
        line = raw.rstrip("\r\n")
        if pending is not None:
            if _CONTINUATION_RE.fullmatch(line):
                yield parse_line(pending + line)
                pending = None
                continue
            yield ParseFailure(TRUNCATED_REQUEST, pending)
            pending = None
        if _is_request_head(line) and len(line) <= MAX_LINE_LENGTH:
            pending = line
            continue
        yield parse_line(line)
    if pending is not None:
        yield ParseFailure(TRUNCATED_REQUEST, pending)
