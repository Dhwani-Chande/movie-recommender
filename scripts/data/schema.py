"""Schema checks for every external data interface.

  * Kafka events (after ``kafka_parser`` has typed them): value ranges.
  * ``/user/<id>`` and ``/movie/<id>`` JSON from the metadata API: required
    fields, types and ranges, plus coercion of the API's quirks (numbers sent
    as strings, missing values sent as the string ``"null"``).
  * Our own ``/recommend`` answer, both the HTTP body the service returns and
    the copy the simulator echoes back into Kafka.

Each check returns a list of ``Violation``; an empty list means valid. The
codes are stable strings because data-quality reports count them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping

from scripts.data.ids import is_valid_movie_id, is_valid_user_id
from scripts.data.kafka_parser import Event, RateEvent, RecommendationEvent, WatchEvent

MAX_RECOMMENDATIONS = 20
MAX_WATCH_MINUTE = 24 * 60  # one stream cannot run longer than a day; observed max is 1257
EARLIEST_EVENT = datetime(2026, 1, 1, tzinfo=timezone.utc)
FUTURE_TOLERANCE = timedelta(days=1)
MAX_AGE = 120
GENDERS = frozenset({"M", "F"})
NULL_STRINGS = frozenset({"", "null", "none", "nan"})


@dataclass(frozen=True)
class Violation:
    field: str
    code: str
    detail: str = ""

    def __str__(self) -> str:
        return f"{self.field}: {self.code}" + (f" ({self.detail})" if self.detail else "")


class SchemaError(ValueError):
    """Raised when a payload must be rejected; carries every violation found."""

    def __init__(self, source: str, violations: list[Violation]):
        self.source = source
        self.violations = violations
        super().__init__(f"{source}: " + "; ".join(str(v) for v in violations))


# --- Kafka events -------------------------------------------------------------------------------


def check_event(event: Event, now: datetime | None = None) -> list[Violation]:
    """Range checks for a parsed Kafka event."""
    now = now or datetime.now(timezone.utc)
    out: list[Violation] = []
    if not EARLIEST_EVENT <= event.timestamp <= now + FUTURE_TOLERANCE:
        out.append(Violation("timestamp", "out_of_range", event.timestamp.isoformat()))
    if isinstance(event, WatchEvent):
        if not 0 <= event.minute <= MAX_WATCH_MINUTE:
            out.append(Violation("minute", "out_of_range", str(event.minute)))
    elif isinstance(event, RateEvent):
        if not 1 <= event.rating <= 5:
            out.append(Violation("rating", "out_of_range", str(event.rating)))
    elif isinstance(event, RecommendationEvent):
        if not 0 <= event.status <= 599:
            out.append(Violation("status", "out_of_range", str(event.status)))
        if event.response_time_ms < 0:
            out.append(Violation("response_time", "out_of_range", str(event.response_time_ms)))
        if event.status == 200:
            out.extend(check_recommendation_list(event.results))
    return out


# --- /recommend ---------------------------------------------------------------------------------


def check_recommendation_list(movies: tuple[str, ...] | list[str], limit: int = MAX_RECOMMENDATIONS) -> list[Violation]:
    """A valid answer is 1..limit unique, servable movie IDs."""
    out: list[Violation] = []
    if not movies:
        out.append(Violation("results", "empty"))
        return out
    if len(movies) > limit:
        out.append(Violation("results", "too_many", str(len(movies))))
    bad = [m for m in movies if not is_valid_movie_id(m)]
    if bad:
        out.append(Violation("results", "bad_movie_id", repr(bad[0])))
    if len(set(movies)) != len(movies):
        out.append(Violation("results", "duplicates"))
    return out


def check_recommendation_body(body: str, limit: int = MAX_RECOMMENDATIONS) -> list[Violation]:
    """Check the exact HTTP body /recommend returns: one line, comma separated, no spaces."""
    if "\n" in body or "\r" in body:
        return [Violation("body", "multiple_lines")]
    if body != body.strip() or " " in body:
        return [Violation("body", "whitespace")]
    return check_recommendation_list(body.split(",") if body else [], limit)


def check_recommend_user_id(user_id: str) -> list[Violation]:
    """Input check for the ``<userid>`` path segment of /recommend."""
    return [] if is_valid_user_id(user_id) else [Violation("user_id", "invalid", user_id[:80])]


# --- metadata API coercion helpers --------------------------------------------------------------


def _is_null(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip().lower() in NULL_STRINGS)


def _coerce_number(value: Any, kind: type) -> int | float | None:
    """Accept a JSON number or a numeric string; bools are rejected. None if null."""
    if _is_null(value):
        return None
    if isinstance(value, bool):
        raise ValueError("boolean is not a number")
    if isinstance(value, (int, float)):
        number = value
    elif isinstance(value, str):
        number = float(value.strip())
    else:
        raise ValueError(f"not a number: {type(value).__name__}")
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError("not finite")
    if kind is int:
        if float(number) != int(number):
            raise ValueError("not an integer")
        return int(number)
    return float(number)


def _coerce_bool(value: Any) -> bool | None:
    if _is_null(value):
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    raise ValueError("not a boolean")


def _coerce_date(value: Any) -> date | None:
    if _is_null(value):
        return None
    if not isinstance(value, str):
        raise ValueError("not a date string")
    return date.fromisoformat(value.strip())


# --- /user/<id> ---------------------------------------------------------------------------------

USER_FIELDS = ("user_id", "age", "occupation", "gender")


@dataclass(frozen=True)
class UserProfile:
    user_id: str
    age: int
    occupation: str
    gender: str
    extra: tuple[tuple[str, Any], ...] = ()  # fields the API sent that we do not know yet


def check_user_payload(payload: Any, expected_id: str | None = None) -> list[Violation]:
    if not isinstance(payload, Mapping):
        return [Violation("payload", "not_an_object")]
    out: list[Violation] = []
    for field in USER_FIELDS:
        if field not in payload or _is_null(payload[field]):
            out.append(Violation(field, "missing"))
    if out:
        return out
    try:
        user_id = _coerce_number(payload["user_id"], int)
        if user_id is None or user_id < 0:
            raise ValueError
        if expected_id is not None and str(user_id) != expected_id:
            out.append(Violation("user_id", "mismatch", f"asked {expected_id}, got {user_id}"))
    except ValueError:
        out.append(Violation("user_id", "bad_type", repr(payload["user_id"])))
    try:
        age = _coerce_number(payload["age"], int)
        if age is None or not 0 < age <= MAX_AGE:
            out.append(Violation("age", "out_of_range", repr(payload["age"])))
    except ValueError:
        out.append(Violation("age", "bad_type", repr(payload["age"])))
    if not isinstance(payload["occupation"], str) or not payload["occupation"].strip():
        out.append(Violation("occupation", "bad_type", repr(payload["occupation"])))
    if not isinstance(payload["gender"], str) or payload["gender"] not in GENDERS:
        out.append(Violation("gender", "unexpected_value", repr(payload["gender"])))
    return out


def parse_user(payload: Any, expected_id: str | None = None) -> UserProfile:
    violations = check_user_payload(payload, expected_id)
    if violations:
        raise SchemaError("user", violations)
    extra = tuple(sorted((k, v) for k, v in payload.items() if k not in USER_FIELDS))
    return UserProfile(
        user_id=str(_coerce_number(payload["user_id"], int)),
        age=int(_coerce_number(payload["age"], int)),
        occupation=payload["occupation"].strip(),
        gender=payload["gender"],
        extra=extra,
    )


# --- /movie/<id> --------------------------------------------------------------------------------

# field -> (kind, minimum, maximum); kind "int"/"float"/"bool"/"date". All may be null.
MOVIE_OPTIONAL_FIELDS: dict[str, tuple[str, float | None, float | None]] = {
    "tmdb_id": ("int", 0, None),
    "budget": ("int", 0, None),
    "revenue": ("int", 0, None),
    "runtime": ("int", 0, MAX_WATCH_MINUTE),
    "vote_average": ("float", 0, 10),
    "vote_count": ("int", 0, None),
    "popularity": ("float", 0, None),
    "adult": ("bool", None, None),
    "release_date": ("date", None, None),
}


@dataclass(frozen=True)
class MovieInfo:
    movie_id: str
    title: str
    genres: tuple[str, ...]
    tmdb_id: int | None = None
    imdb_id: str | None = None
    budget: int | None = None
    revenue: int | None = None
    runtime: int | None = None
    vote_average: float | None = None
    vote_count: int | None = None
    popularity: float | None = None
    adult: bool | None = None
    release_date: date | None = None
    original_language: str | None = None


def _coerce_field(kind: str, value: Any) -> Any:
    if kind == "int":
        return _coerce_number(value, int)
    if kind == "float":
        return _coerce_number(value, float)
    if kind == "bool":
        return _coerce_bool(value)
    return _coerce_date(value)


def check_movie_payload(payload: Any, expected_id: str | None = None) -> list[Violation]:
    if not isinstance(payload, Mapping):
        return [Violation("payload", "not_an_object")]
    out: list[Violation] = []
    movie_id = payload.get("id")
    if not is_valid_movie_id(movie_id):
        out.append(Violation("id", "missing" if _is_null(movie_id) else "bad_type", repr(movie_id)))
    elif expected_id is not None and movie_id != expected_id:
        out.append(Violation("id", "mismatch", f"asked {expected_id}, got {movie_id}"))
    title = payload.get("title")
    if not isinstance(title, str) or _is_null(title):
        out.append(Violation("title", "missing" if _is_null(title) else "bad_type"))
    genres = payload.get("genres")
    if not isinstance(genres, list):
        out.append(Violation("genres", "missing" if genres is None else "bad_type"))
    elif any(not isinstance(g, Mapping) or not isinstance(g.get("name"), str) or not g["name"] for g in genres):
        out.append(Violation("genres", "bad_type", "each genre needs a name"))
    for field, (kind, low, high) in MOVIE_OPTIONAL_FIELDS.items():
        if field not in payload:
            continue
        try:
            value = _coerce_field(kind, payload[field])
        except (ValueError, TypeError):
            out.append(Violation(field, "bad_type", repr(payload[field])[:80]))
            continue
        if value is None or kind in ("bool", "date"):
            continue
        if (low is not None and value < low) or (high is not None and value > high):
            out.append(Violation(field, "out_of_range", repr(payload[field])))
    return out


def parse_movie(payload: Any, expected_id: str | None = None) -> MovieInfo:
    violations = check_movie_payload(payload, expected_id)
    if violations:
        raise SchemaError("movie", violations)
    values = {field: _coerce_field(kind, payload[field])
              for field, (kind, _, _) in MOVIE_OPTIONAL_FIELDS.items() if field in payload}
    imdb = payload.get("imdb_id")
    language = payload.get("original_language")
    return MovieInfo(
        movie_id=payload["id"],
        title=payload["title"],
        genres=tuple(g["name"] for g in payload["genres"]),
        imdb_id=None if _is_null(imdb) else str(imdb),
        original_language=None if _is_null(language) else str(language),
        **values,
    )
