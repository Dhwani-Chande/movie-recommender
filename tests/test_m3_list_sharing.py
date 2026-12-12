from scripts.m3.list_sharing import by_day


def row(ts, status, results):
    return {"ts": ts, "status": status, "results": results}


def test_share_counts_only_successful_answers_per_day():
    days = by_day([
        row("2026-12-04T00:00:00", "200", "a,b"), row("2026-12-04T01:00:00", "200", "a,b"),
        row("2026-12-04T02:00:00", "200", "c,d"), row("2026-12-04T03:00:00", "0", "error"),
        row("2026-12-05T00:00:00", "200", "e,f"),
    ])
    assert days["2026-12-04"] == {"answers": 3, "most_common_list": 2, "share": 2 / 3, "distinct_lists": 2}
    assert days["2026-12-05"]["share"] == 1
