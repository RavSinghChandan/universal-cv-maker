"""End to end without the network: the model is replaced by a fake that returns canned answers."""
import hashlib
import subprocess

import pytest

from app import pipeline, tailor
from tests.conftest import model
from app.build import ATS_PREAMBLE, searchable
from app.config import MASTER_CV
from app.master import Master

JD = ("We need an engineer with Python, FastAPI, Kafka and LangGraph to build agentic systems. Rust is a plus. " * 3)


@pytest.fixture(autouse=True)
def outputs(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "OUTPUT_DIR", tmp_path)
    return tmp_path


def fake(slots, keywords=None):
    kws = keywords or [{"term": "Python", "importance": 3, "have": True, "aliases": []},
                       {"term": "Kafka", "importance": 3, "have": True, "aliases": []},
                       {"term": "Rust", "importance": 1, "have": False, "aliases": []}]
    return model({"keywords": kws, "slots": slots, "oss_order": [4, 3, 2, 1, 0], "notes": "n"})


def text_of(folder, meta):
    return subprocess.run(["pdftotext", str(folder / meta["folder"] / meta["pdf"]), "-"],
                          capture_output=True, text=True).stdout


def test_tailored_cv_is_one_page_keeps_facts_and_never_touches_the_master(monkeypatch, outputs):
    before = hashlib.sha256(MASTER_CV.read_bytes()).hexdigest()
    monkeypatch.setattr(tailor, "chat_json", fake({
        "headline": "Backend Engineer | Python · Kafka",
        "summary": "Backend engineer with **4+ years** of Python & Kafka services (tested_code, {x}).",
    }))
    meta = pipeline.create_cv("Café & Sons #1", "Backend Engineer", JD)
    assert meta["pages"] == 1
    assert meta["pdf"] == pipeline.file_stem(meta["company"], "Backend Engineer", "4Yrs") + ".pdf"
    txt = text_of(outputs, meta)
    for fact in ("Northwind Labs", "Sep 2026", "Contoso Systems", "Nov 2025", "Initech", "Acme Ventures", "CGPA: 8.5",
                 "Example Institute", "Backend Engineer | Python"):
        assert fact in txt, fact
    assert "tested_code, {x}" in txt            # special characters survive as plain text
    assert hashlib.sha256(MASTER_CV.read_bytes()).hexdigest() == before
    # the layout is the master's: only the changed slots differ
    new_tex = (outputs / meta["folder"] / meta["tex"]).read_text()
    master = Master(MASTER_CV)
    assert new_tex == searchable(new_tex)                      # the no-ligature preamble is in the delivered .tex
    plain = new_tex.replace(ATS_PREAMBLE, "")
    assert plain.split("\\begin{document}")[0] == master.raw.split("\\begin{document}")[0]
    assert plain.count("\n") == master.raw.count("\n")


def test_invented_claims_are_replaced_by_the_master_wording(monkeypatch, outputs):
    master = Master(MASTER_CV)
    monkeypatch.setattr(tailor, "chat_json", fake({
        "exp:Initech:0": "Built Rust services handling 900K+ requests.",        # Rust is not held; 900K+ is new
        "summary": "Engineer with **9+ years** of experience.",
    }))
    meta = pipeline.create_cv("X", "Y", JD)
    assert meta["warnings"] and not meta["changes"]
    assert meta["ats"]["gaps"] == ["Rust"]
    assert master.slot("exp:Initech:0").plain in text_of(outputs, meta).replace("\n", " ")


def test_wording_that_does_not_fit_one_page_is_never_delivered(monkeypatch, outputs):
    monkeypatch.setattr(tailor, "_limits", lambda m: {s.id: 5000 for s in m.slots})
    long = "Python and Kafka services for banking customers across many regions and teams. " * 8
    slots = {s.id: long for s in Master(MASTER_CV).slots if s.kind in ("exp", "proj")}
    monkeypatch.setattr(tailor, "chat_json", fake(slots))
    meta = pipeline.create_cv("Big Co", "Engineer", JD)
    assert meta["pages"] == 1 and long.strip() not in [c["after"] for c in meta["changes"]]


def test_short_description_is_refused():
    with pytest.raises(ValueError):
        pipeline.create_cv("A", "B", "too short")


def test_company_and_role_are_read_from_the_pasted_posting(monkeypatch, outputs):
    monkeypatch.setattr(tailor, "extract_job", lambda text: {"company": "Sarvam AI", "role": "Applied AI Engineer"})
    monkeypatch.setattr(tailor, "chat_json", fake({}))
    meta = pipeline.create_cv("", "", JD)
    assert (meta["company"], meta["role"]) == ("Sarvam AI", "Applied AI Engineer")
    assert meta["pdf"] == pipeline.file_stem(meta["company"], "Applied AI Engineer", "4Yrs") + ".pdf"


def test_unknown_company_falls_back_instead_of_failing(monkeypatch, outputs):
    monkeypatch.setattr(tailor, "extract_job", lambda text: {"company": "", "role": "Data Engineer"})
    monkeypatch.setattr(tailor, "chat_json", fake({}))
    meta = pipeline.create_cv("", "", JD)
    assert meta["pdf"] == pipeline.file_stem(meta["company"], "Data Engineer", "4Yrs") + ".pdf"


def _fake_cv(root, name, created):
    d = root / name
    d.mkdir()
    (d / "x.pdf").write_bytes(b"%PDF")
    (d / "meta.json").write_text(
        '{"company":"C","role":"R","created":"%s","folder":"%s","pdf":"x.pdf","tex":"x.tex","pages":1,'
        '"ats":{"percent":90,"holdable_percent":95}}' % (created, name), encoding="utf-8")


def test_only_the_newest_three_cvs_are_kept(outputs):
    for i in range(5):
        _fake_cv(outputs, f"cv{i}", f"2026-11-29T10:0{i}:00")
    removed = pipeline.prune()
    assert sorted(removed) == ["cv0", "cv1"]
    assert [h["folder"] for h in pipeline.history()] == ["cv4", "cv3", "cv2"]
    assert not (outputs / "cv0").exists()


def test_prune_leaves_a_run_that_is_still_in_progress(outputs):
    (outputs / "running").mkdir()          # no meta.json yet, but brand new
    assert pipeline.prune() == []
    assert (outputs / "running").exists()


def test_delete_removes_one_cv_and_refuses_anything_else(outputs):
    _fake_cv(outputs, "a", "2026-11-29T10:00:00")
    _fake_cv(outputs, "b", "2026-11-29T10:01:00")
    assert pipeline.delete("a") is True
    assert not (outputs / "a").exists() and (outputs / "b").exists()
    assert pipeline.delete("a") is False            # already gone
    assert pipeline.delete("../a") is False         # path tricks stay inside the outputs folder
    assert pipeline.delete("nope") is False


def test_creating_a_fourth_cv_deletes_the_oldest(monkeypatch, outputs):
    monkeypatch.setattr(tailor, "chat_json", fake({"headline": "Backend Engineer | Python · Kafka"}))
    for i in range(3):
        _fake_cv(outputs, f"old{i}", f"2026-01-0{i + 1}T10:00:00")
    meta = pipeline.create_cv("Acme", "Backend Engineer", JD)
    names = [h["folder"] for h in pipeline.history()]
    assert len(names) == 3 and names[0] == meta["folder"]
    assert "old0" not in names


@pytest.mark.parametrize("role,want", [
    ("Backend Engineer (Java)", "Backend Engineer"),
    ("Senior Software Engineer II \u2013 GenAI Platform", "Senior Software Engineer"),
    ("Software Engineer, AI & Data Platforms", "Software Engineer"),
    ("Applied AI Engineer - Bengaluru | Hybrid", "Applied AI Engineer"),
    ("Machine Learning Engineer III", "Machine Learning Engineer"),
    ("Staff Forward Deployed Software Engineer Platform Security Team", "Staff Forward Deployed Software"),
])
def test_file_name_uses_only_the_short_designation(role, want):
    assert pipeline.short_title(role) == want


def test_years_come_from_the_cv_and_the_name_stays_short():
    assert pipeline.years_of_experience(Master(MASTER_CV)) == "4Yrs"
    assert len(pipeline.slug(pipeline.short_title("Senior Principal Distributed Systems Reliability Engineer"), 32)) <= 32


def test_download_name_is_name_company_position_years():
    assert pipeline.file_stem("SAP", "AI Engineer", "4Yrs") == "A_Morgan_SAP_AI_Engineer_4Yrs"
    assert pipeline.file_stem("HCLTech", "Senior Software Engineer II - Pay", "4Yrs") == "A_Morgan_HCLTech_Senior_Software_Engineer_4Yrs"


# ---------------------------------------------------------------- the ATS target: 100 (default), 99, 98
def _stuck_at(monkeypatch, percent):
    """The model's answer scores ``percent`` every round and nothing can be placed by code: only the target decides when to stop."""
    calls = []
    answer = model({"keywords": [{"term": "Python", "importance": 3}], "slots": {}, "oss_order": None, "notes": ""})

    def chat(prompt, retries=2, system=None):
        if system is None:
            calls.append(1)          # count only the tailoring rounds
        return answer(prompt, retries, system)

    monkeypatch.setattr(tailor, "chat_json", chat)
    monkeypatch.setattr(tailor, "fill_missing", lambda *a, **k: [])
    result = {"percent": percent, "holdable_percent": percent, "found": [], "missing": ["Kafka"], "gaps": []}
    monkeypatch.setattr(pipeline.ats, "score", lambda keywords, text: dict(result))
    return calls


def test_the_default_target_is_100():
    assert pipeline.TARGETS == (100, 99, 98) and pipeline.DEFAULT_TARGET == 100


@pytest.mark.parametrize("got,target,rounds,met", [
    (98, 100, pipeline.MAX_ROUNDS, False),    # 98% is not enough for a 100% target: keeps working, then says so
    (99, 100, pipeline.MAX_ROUNDS, False),
    (100, 100, 1, True),
    (98, 99, pipeline.MAX_ROUNDS, False),
    (99, 99, 1, True),
    (100, 99, 1, True),
    (98, 98, 1, True),                        # a 98% target stops as soon as 98% is reached
    (97, 98, pipeline.MAX_ROUNDS, False),
])
def test_rounds_stop_when_the_chosen_target_is_met(monkeypatch, outputs, got, target, rounds, met):
    calls = _stuck_at(monkeypatch, got)
    meta = pipeline.create_cv("Acme", "Backend Engineer", JD, target=target)
    assert (len(calls), meta["rounds"]) == (rounds, rounds)
    assert (meta["target"], meta["target_met"]) == (target, met)
    assert bool([w for w in meta["warnings"] if f"Below the {target}% target" in w]) is (not met)


def test_cv_is_made_at_100_when_no_target_is_given(monkeypatch, outputs):
    _stuck_at(monkeypatch, 100)
    assert pipeline.create_cv("Acme", "Backend Engineer", JD)["target"] == 100


@pytest.mark.parametrize("bad", [97, 101, 0, 50, True, "99", None])
def test_any_other_target_is_refused(bad):
    with pytest.raises(ValueError, match="100%, 99%, 98%"):
        pipeline.create_cv("Acme", "Backend Engineer", JD, target=bad)


def test_a_real_run_reports_the_percent_it_reached_and_the_target(monkeypatch, outputs):
    monkeypatch.setattr(tailor, "chat_json", fake({"headline": "Backend Engineer | Python · Kafka"}))
    for target in (100, 99, 98):
        meta = pipeline.create_cv("Acme", "Backend Engineer", JD, target=target)
        assert meta["target"] == target and meta["pages"] == 1
        assert meta["target_met"] is (meta["ats"]["holdable_percent"] >= target)


def test_a_real_run_explains_what_is_missing_and_how_to_close_it(monkeypatch, outputs):
    answer = model({"keywords": [{"term": "Python", "importance": 3}, {"term": "Rust", "importance": 3}],
                    "slots": {}, "oss_order": None, "notes": ""})

    def chat(prompt, retries=2, system=None):
        if system == tailor.ADVISE_SYSTEM:
            return {"advice": [{"phrase": "Rust", "why": "systems work", "how": "build a small Rust service"}]}
        return answer(prompt, retries, system)

    monkeypatch.setattr(tailor, "chat_json", chat)
    meta = pipeline.create_cv("Acme", "Backend Engineer", JD)
    assert meta["ats"]["holdable_percent"] == 100 and meta["ats"]["gaps"] == ["Rust"]
    assert meta["improve"] == [{"phrase": "Rust", "importance": 3, "why": "systems work", "how": "build a small Rust service"}]
    assert meta["coverage"] == {"in_cv": 1, "total": 2}


def test_advice_failure_never_blocks_the_cv(monkeypatch, outputs):
    answer = model({"keywords": [{"term": "Python", "importance": 3}, {"term": "Rust", "importance": 3}],
                    "slots": {}, "oss_order": None, "notes": ""})

    def chat(prompt, retries=2, system=None):
        if system == tailor.ADVISE_SYSTEM:
            raise RuntimeError("down")
        return answer(prompt, retries, system)

    monkeypatch.setattr(tailor, "chat_json", chat)
    meta = pipeline.create_cv("Acme", "Backend Engineer", JD)
    assert meta["improve"][0]["phrase"] == "Rust" and meta["improve"][0]["why"]
