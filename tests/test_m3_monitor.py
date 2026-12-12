from datetime import datetime, timezone
import json

from scripts.m3.monitor import accuracy, alerts, ingest_batch, open_database, seed, summarize


def envelope(offset, timestamp, action):
    return json.dumps({"topic": "movielog4", "partition": 0, "offset": offset,
                       "payload": f"{timestamp},1,{action}"})


def test_kafka_offsets_keep_replays_from_double_counting(tmp_path):
    path = tmp_path / "events.db"
    records = [envelope(0, "2026-12-08T12:00:00",
                        "recommendation request team04, status 200, result: a, b, 21 ms"),
               envelope(1, "2026-12-08T12:01:00", "GET /data/m/a/0.mpg")]
    with open_database(path) as db:
        ingest_batch(db, records)
    with open_database(path) as db:
        ingest_batch(db, records)
        assert db.execute("SELECT count(*), min(outcome) FROM requests").fetchone() == (1, "timely_success")
        assert db.execute("SELECT count(*) FROM watches").fetchone()[0] == 1
        assert db.execute("SELECT position FROM offsets").fetchone()[0] == 1


def test_hit_rate_requires_the_full_follow_up_and_excludes_same_time_watches(tmp_path):
    start = datetime(2026, 12, 8, 1, tzinfo=timezone.utc).timestamp()
    now = start + 25 * 3600 + 300
    with open_database(tmp_path / "events.db") as db:
        for hour in range(25):
            db.execute("INSERT INTO requests VALUES (?, ?, ?, ?, ?)",
                       (start + hour * 3600 + 5, "1", "a", "timely_success", 21))
        db.execute("INSERT INTO requests VALUES (?, ?, ?, ?, ?)",
                   (start + 25 * 3600 - 1, None, None, "non_200", 900))
        db.execute("INSERT INTO watches VALUES (?, ?, ?)", ("1", "a", start + 5))
        assert accuracy(db, now)["hits"] == 0
        db.execute("UPDATE watches SET ts=?", (start + 500,))
        assert accuracy(db, now)["rate"] == 1
        db.execute("DELETE FROM requests WHERE ts=?", (start + 7 * 3600 + 5,))
        assert accuracy(db, now)["rate"] is None


def test_seeded_history_stops_a_rewatch_from_counting_as_a_hit(tmp_path):
    history = tmp_path / "watches.csv"
    history.write_text("user_id,movie_id,max_minute,first_ts,last_ts\n1,a,90,2026-11-01T00:00:00,2026-11-01T01:30:00\n")
    rewatch = datetime(2026, 12, 8, 2, tzinfo=timezone.utc).timestamp()
    first = datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp()
    with open_database(tmp_path / "events.db") as db:
        db.execute("INSERT INTO watches VALUES (?, ?, ?)", ("1", "a", rewatch))
        db.commit()
        seed(db, history)
        seed(db, history)
        assert db.execute("SELECT user, movie, ts FROM watches").fetchall() == [("1", "a", first)]


def test_alerts_distinguish_no_data_from_downtime(tmp_path):
    with open_database(tmp_path / "events.db") as db:
        report = summarize(db, 100_000, {"distributions": {}}, .192, None, (.075, .30))
    assert report["availability"]["rate"] is None
    assert alerts(report, False) == {"kafka_telemetry_stale", "standby_unhealthy"}
