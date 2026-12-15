"""The HTTP layer: the target is validated, defaults to 100 and reaches the pipeline."""
import pytest
from fastapi.testclient import TestClient

from app import pipeline, tailor
from tests.conftest import model
from app.main import app

client = TestClient(app)
JD = ("We need an engineer with Python, FastAPI, Kafka and LangGraph to build agentic systems. Rust is a plus. " * 3)


@pytest.fixture(autouse=True)
def outputs(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(tailor, "chat_json", model({
        "keywords": [{"term": "Python", "importance": 3}],
        "slots": {"headline": "Backend Engineer | Python · Kafka"}, "oss_order": None, "notes": ""}))
    return tmp_path


def test_no_target_means_100():
    r = client.post("/api/generate", json={"jd": JD, "company": "Acme", "role": "Backend Engineer"})
    assert r.status_code == 200 and r.json()["target"] == 100


@pytest.mark.parametrize("target", [100, 99, 98])
def test_each_button_value_reaches_the_pipeline(target):
    r = client.post("/api/generate", json={"jd": JD, "company": "Acme", "role": "Backend Engineer", "target": target})
    assert r.status_code == 200
    assert r.json()["target"] == target and r.json()["target_met"] is True


@pytest.mark.parametrize("bad", [97, 101, 0, "high", None])
def test_other_targets_are_rejected_before_any_work_is_done(bad, monkeypatch):
    monkeypatch.setattr(tailor, "chat_json", lambda *a, **k: pytest.fail("the model must not be called"))
    r = client.post("/api/generate", json={"jd": JD, "company": "Acme", "role": "Backend Engineer", "target": bad})
    assert r.status_code == 422
