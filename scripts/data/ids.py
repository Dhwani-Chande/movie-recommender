"""ID rules shared by the Kafka parser, the metadata API client and the schema checks.

These match what the recommendation service accepts (service.py) and what the
model loaders validate, so an ID that passes here can be served.
"""

from __future__ import annotations

import re

USER_ID_RE = re.compile(r"[0-9]{1,64}")
_BAD_MOVIE_CHARS = re.compile(r"[\s,/\\\x00-\x1f\x7f]")


def is_valid_user_id(value: object) -> bool:
    """A user ID is 1-64 ASCII digits, as a string."""
    return isinstance(value, str) and USER_ID_RE.fullmatch(value) is not None


def is_valid_movie_id(value: object) -> bool:
    """A movie ID is the platform slug, e.g. ``the+matrix+1999``.

    It must be nonempty and free of whitespace, delimiters (``,``, ``/``,
    ``\\``) and control characters, because the service joins IDs with commas
    and the stream embeds them in URL paths.
    """
    return isinstance(value, str) and bool(value) and _BAD_MOVIE_CHARS.search(value) is None
