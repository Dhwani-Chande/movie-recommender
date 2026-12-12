import pytest

pd = pytest.importorskip("pandas")

from scripts.data.merge_snapshot import merge_ratings, merge_watches  # noqa: E402

T = pd.Timestamp


def watches(*rows):
    return pd.DataFrame(rows, columns=["user_id", "movie_id", "max_minute", "first_ts", "last_ts"])


def test_watch_seen_in_both_snapshots_becomes_one_row():
    old = watches((1, "a", 5, T("2026-11-01"), T("2026-11-01")))
    new = watches((1, "a", 90, T("2026-12-01"), T("2026-12-02")), (2, "a", 0, T("2026-12-03"), T("2026-12-03")))
    merged = merge_watches(old, new)
    assert merged.values.tolist() == [
        [1, "a", 90, T("2026-11-01"), T("2026-12-02")],
        [2, "a", 0, T("2026-12-03"), T("2026-12-03")],
    ]


def test_latest_rating_wins():
    columns = ["user_id", "movie_id", "rating", "ts"]
    old = pd.DataFrame([(1, "a", 2, T("2026-11-01"))], columns=columns)
    new = pd.DataFrame([(1, "a", 5, T("2026-12-01"))], columns=columns)
    assert merge_ratings(old, new).rating.tolist() == [5]


def test_a_merged_watch_keeps_its_first_start_for_the_split():
    """A rewatch in the new data must not make an old watch look recent."""
    old = watches((1, "a", 5, T("2026-11-01"), T("2026-11-01")))
    new = watches((1, "a", 5, T("2026-12-05"), T("2026-12-05")), (1, "b", 5, T("2026-12-04"), T("2026-12-04")))
    assert merge_watches(old, new).movie_id.tolist() == ["a", "b"]
