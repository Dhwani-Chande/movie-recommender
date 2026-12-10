from datetime import timedelta

import pytest

from scripts.m3.fairness import Observation
from scripts.m3.feedback import utc_time
from scripts.m3.history_equity import analyze, band_of

SHOWN = utc_time("2026-11-19T00:00:00Z")
HOUR = timedelta(hours=1)


def user(movies):
    return Observation(SHOWN, True, (SHOWN, movies))


def test_bands():
    assert [band_of(n) for n in (0, 1, 2, 4, 5, 9, 10, 99)] == ["0", "1", "2-4", "2-4", "5-9", "5-9", "10+", "10+"]


def test_groups_hits_and_common_list():
    cohort = {"1": user(("a", "b")), "2": user(("a", "b")), "3": user(("c",)), "4": Observation(SHOWN, False)}
    watches = [
        (SHOWN + HOUR, "1", "a"),                      # hit, no earlier history
        (SHOWN - HOUR, "2", "x"), (SHOWN - 2 * HOUR, "2", "y"),  # two earlier watches
        (SHOWN + HOUR, "2", "z"),                      # started a movie we did not list
        (SHOWN + 25 * HOUR, "3", "c"),                 # listed movie, but after 24 hours
        (SHOWN + HOUR, "4", "a"),                      # never had a timely answer
    ]
    result = analyze(cohort, watches)
    assert result["users_given_most_common_list"] == 2 and result["distinct_lists"] == 2
    groups = result["groups"]
    assert groups["all"]["users"] == 3 and groups["all"]["hits"] == 1
    assert groups["history 2+"] == {
        "users": 1, "hits": 0, "hit_rate": 0.0, "started_any_movie_rate": 1.0,
        "hit_rate_among_users_who_started_a_movie": 0.0, "share_given_most_common_list": 1.0,
        "hit_rate_most_common_list": 0.0, "hit_rate_other_lists": None,
    }
    assert groups["history 0-1"]["started_any_movie_rate"] == 0.5


def test_rejects_window_without_timely_answers():
    with pytest.raises(ValueError):
        analyze({"1": Observation(SHOWN, False)}, [])
