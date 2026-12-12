import hashlib
import json
import logging
from pathlib import Path

import pytest

from scripts.m3.provenance import trace
from service import create_app


@pytest.fixture
def release(tmp_path):
    model = tmp_path / "model.json"
    model.write_text(json.dumps({"popular_movies": ["fallback"], "recommendations": {"1234567": ["film"]}}))
    manifest = model.with_name("manifest.json")
    manifest.write_text(json.dumps({
        "model": {"sha256": hashlib.sha256(model.read_bytes()).hexdigest()},
        "pipeline": {"git_commit": "a" * 40},
        "snapshot_id": "fixture",
        "inputs": {"train": {"sha256": "b" * 64}},
    }))
    return model, manifest


def test_trace_matches_served_response(release, monkeypatch, caplog):
    model, manifest = release
    monkeypatch.setenv("M3_PROVENANCE_KEY", "k" * 32)
    caplog.set_level(logging.INFO, logger="scripts.m3.provenance")
    client = create_app(model).test_client()

    response = client.get("/recommend/1234567")
    request_id = response.headers["X-Recommendation-ID"]
    assert client.get("/recommend/1234567").headers["X-Recommendation-ID"] != request_id
    assert "X-Recommendation-ID" not in client.get("/health").headers
    assert "X-Recommendation-ID" not in client.get("/recommend/invalid").headers
    assert "1234567" not in caplog.text

    result = trace(caplog.messages, request_id, manifest)
    assert result["recommendation"]["model_sha256"] == response.headers["X-Model-SHA256"]
    assert result["recommendation"]["response_sha256"] == hashlib.sha256(response.data).hexdigest()
    assert result["pipeline"]["git_commit"] == "a" * 40
    assert result["snapshot_id"] == "fixture"
    assert result["inputs"]["train"]["sha256"] == "b" * 64
    assert "user_token" not in result["recommendation"]

    data = json.loads(manifest.read_text())
    data["snapshot_id"] = "wrong-data"
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="manifest hash"):
        trace(caplog.messages, request_id, manifest)


def test_audit_requires_matching_release(release, monkeypatch):
    model, _ = release
    monkeypatch.setenv("M3_PROVENANCE_KEY", "k" * 32)
    model.write_text('{"popular_movies":["another"],"recommendations":{}}')
    with pytest.raises(ValueError, match="model hash"):
        create_app(model)


def test_audit_is_opt_in(release, monkeypatch):
    model, _ = release
    monkeypatch.delenv("M3_PROVENANCE_KEY", raising=False)
    assert "X-Recommendation-ID" not in create_app(model).test_client().get("/recommend/1234567").headers


def test_pipeline_fingerprint_identifies_local_edits(tmp_path, monkeypatch):
    from scripts.model_a import retrain

    source = Path(tmp_path) / "file.py"
    source.write_text("# first version\n")
    monkeypatch.setattr(retrain, "ROOT", tmp_path)
    monkeypatch.setattr(retrain, "PIPELINE_FILES", ("file.py",))
    initial = retrain.pipeline_version()
    assert initial["git_commit"] is None
    source.write_text("# second version\n")
    assert retrain.pipeline_version()["code_sha256"] != initial["code_sha256"]
