from datetime import datetime, timedelta
import hashlib
import json

from scripts.m3.cohort import arm_for, token_for
from scripts.cold_start.store import ColdStartStore
from scripts.m3.experiment import FOLLOW_UP, compare, join_kafka
from scripts.m3.feedback import Exposure
from service import create_app


def test_experiment_follows_first_response_and_reports_unscored_assignments():
    start = datetime(2026, 12, 7, 12)
    assignments = {user: (arm, start) for user, arm in (
        ("1", "control"), ("2", "control"), ("3", "treatment"), ("4", "treatment"),
    )}
    exposures = {user: Exposure(start, ("film",), 10) for user in ("1", "3", "4")}
    watches = [(start, "1", "film"), (start + FOLLOW_UP, "3", "film")]
    result = compare(assignments, exposures, watches)
    assert result["arms"]["control"] == {"assigned": 2, "scored": 1, "hits": 0}
    assert result["arms"]["treatment"] == {"assigned": 2, "scored": 2, "hits": 1}
    assert result["difference_percentage_points"] == 50
    assert result["difference_ci_95_percentage_points"][0] < 50


def test_no_enrollment_reports_no_effect():
    assert compare({}, {}, [])["outcome"] == "insufficient eligible observations"


def test_configured_experiment_assigns_users_and_logs_fallback(tmp_path, monkeypatch, caplog):
    key = b"q" * 32
    monkeypatch.setenv("M3_PROVENANCE_KEY", key.decode())
    model = tmp_path / "model.json"
    model.write_text('{"popular_movies":["popular"],"recommendations":{"1":["known"]}}')
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    (tmp_path / "manifest.json").write_text(json.dumps({"model": {"sha256": digest}}))
    cohort = tmp_path / "experiment.json"
    start, end = "2020-01-01T00:00:00Z", "2090-01-01T00:00:00Z"
    users = {}
    for i in range(2, 500):
        user = str(i)
        arm = arm_for(key, "test", token_for(key, user))
        users.setdefault(arm, user)
        if len(users) == 2:
            break
    cohort.write_text(json.dumps({"study": "test", "start_utc": start, "end_utc": end,
                                  "model_sha256": digest, "users": {
                                      token_for(key, users["control"]): [],
                                      token_for(key, users["treatment"]): ["Comedy"],
                                      token_for(key, "999"): [],
                                  }}))
    monkeypatch.setenv("M3_EXPERIMENT_FILE", str(cohort))
    caplog.set_level("INFO", logger="scripts.m3.provenance")
    catalog = [{"movie_id": "comedy", "genres": ["Comedy"]}]
    store = ColdStartStore(catalog, ["popular"])
    app = create_app(model, cold_start=store)
    client = app.test_client()
    for arm, user in users.items():
        assert client.get("/recommend/" + user).get_data(as_text=True) == (
            "comedy,popular" if arm == "treatment" else "popular"
        )
        audit = json.loads(caplog.messages[-1].split("recommendation_audit ", 1)[1])
        assert audit["experiment"]["arm"] == arm
        assert audit["ranking"] == ("cold_start" if arm == "treatment" else "popularity")
    assert client.get("/recommend/999").get_data(as_text=True) == "popular"
    assert "experiment" in caplog.messages[-1]
    client.get("/recommend/1")
    assert "experiment" not in json.loads(caplog.messages[-1].split("recommendation_audit ", 1)[1])
    store.close()


def test_experiment_rejects_ambiguous_echoes(tmp_path):
    from types import SimpleNamespace

    key = b"q" * 32
    start = datetime.fromisoformat("2026-12-08T00:00:00+00:00")
    end = start + timedelta(hours=1)
    cohort = SimpleNamespace(start=start, end=end, key=key)
    watch_list = hashlib.sha256(b"movie").hexdigest()
    one, two = [token_for(key, user) for user in ("1", "2")]
    audit = {one: (start.replace(tzinfo=None), watch_list, "control", "popularity"),
             two: (start.replace(tzinfo=None), watch_list, "treatment", "cold_start")}
    requests = tmp_path / "requests.csv"
    records = [f"{start.isoformat()},1,200,movie,20", f"{start.isoformat()},2,200,movie,20",
               f"{(start + timedelta(seconds=1)).isoformat()},2,200,movie,20"]
    records += [f"{(start + timedelta(hours=h)).isoformat()},9,400,,20" for h in range(1, 26)]
    requests.write_text("ts,user_id,status,results,response_time\n" + "\n".join(records) + "\n")
    _, matched, people, quality = join_kafka(requests, cohort, audit)
    assert set(matched) == {one}
    assert people == {one: "1"}
    assert quality["treatment"]["ambiguous"] == 1
