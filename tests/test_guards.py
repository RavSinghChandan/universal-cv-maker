import pytest

from app import ats, tailor
from app.config import MASTER_CV
from app.master import Master

M = Master(MASTER_CV)
TEXT = M.text_of() + "\n" + "\n".join(M.oss_plain())


def check(slot_id, new, hold_false=()):
    s = M.slot(slot_id)
    return tailor.check_slot(M, s, new, list(hold_false), set(), TEXT)


def test_matcher_handles_phrases_hyphens_and_plurals():
    t = "spring boot, multi-agent systems, ci/cd, c++, node.js, javascript"
    assert ats.present("Spring Boot", t) and ats.present("multi agent system", t)
    assert ats.present("CI/CD", t) and ats.present("C++", t) and ats.present("Node.js", t)
    assert not ats.present("java", t) and not ats.present("go", t)


def test_score_separates_gaps_from_missing():
    kws = [{"term": "Kafka", "have": True, "importance": 3},
           {"term": "Terraform", "have": False, "importance": 2},
           {"term": "Redis", "have": True, "importance": 1}]
    r = ats.score(kws, "kafka services")
    assert r["found"] == ["Kafka"] and r["missing"] == ["Redis"] and r["gaps"] == ["Terraform"]
    assert r["holdable_percent"] == 75 and r["percent"] == 50


def test_percent_rounds_down_so_100_means_everything_is_in():
    kws = [{"term": f"skill{i}", "have": True, "importance": 3} for i in range(83)]   # 83 x 3 = 249
    kws.append({"term": "last", "have": True, "importance": 1})                      # + 1 = 250
    text = " ".join(f"skill{i}" for i in range(83))                                  # all but "last": 249 / 250 = 99.6%
    assert ats.score(kws, text)["holdable_percent"] == 99
    assert ats.score(kws, text + " last")["holdable_percent"] == 100


def test_invented_numbers_are_rejected():
    assert check("exp:Globex Software --- Skyline Air:0", "Built Java microservices handling 900K+ transactions a day.")
    assert check("exp:Globex Software --- Skyline Air:0", "Built Java microservices handling 500K+ transactions a day.") is None


def test_experience_total_cannot_change():
    assert check("summary", "Engineer with **6+ years** building systems.")
    assert check("summary", "Engineer building systems.") == "dropped 4+ years"


def test_headline_cannot_gain_seniority_or_exceed_length():
    assert "seniority" in check("headline", "Senior AI Engineer | RAG")
    assert check("headline", "Applied AI Engineer | RAG · Agents") is None


def test_unsupported_keywords_are_rejected():
    why = check("exp:Initech:0", "Built Terraform modules and REST APIs.", hold_false=["Terraform"])
    assert why and "Terraform" in why


def test_skill_rows_keep_only_known_items():
    vocab, _ = tailor.vocabulary(M, ["Node.js"])
    row, dropped = tailor.clean_skill_row("Python, Node.js, Terraform, Kafka, Go", vocab)
    assert row == "Python, Node.js, Kafka" and dropped == ["Terraform", "Go"]


def test_only_the_cv_or_checked_evidence_makes_a_phrase_held(monkeypatch):
    from app import tailor
    monkeypatch.setattr(tailor, "chat_json", lambda *a, **k: {"supported": [
        {"phrase": "cloud platforms", "evidence": "AWS"},
        {"phrase": "Rust", "evidence": "wrote Rust services"}]})     # evidence that is not in the CV
    got = tailor.classify([{"term": t, "importance": 2} for t in ("Kafka", "cloud platforms", "Rust")], "Kafka on AWS")
    assert {k["term"]: k["have"] for k in got} == {"Kafka": True, "cloud platforms": True, "Rust": False}


def test_fill_missing_never_deletes_an_existing_skill():
    from app import tailor
    from app.config import MASTER_CV
    from app.master import Master
    m = Master(MASTER_CV)
    kws = [{"term": "Model Context Protocol (MCP)", "importance": 3, "have": True, "aliases": ["MCP"]}]
    slots = {}
    tailor.fill_missing(m, slots, kws, ["Model Context Protocol (MCP)"], ["Model Context Protocol (MCP)"])
    for sid, text in slots.items():
        row = next(s for s in m.slots if s.id == sid)
        assert len(text) <= tailor.ROW_ONE_LINE
        for item in tailor._split_items(row.plain):
            assert item in text


def test_a_skill_row_the_model_shortened_gets_its_skills_back():
    out = tailor.keep_master_skills("Python, Kafka, LangGraph", "LangGraph, Python, Rust")
    assert out == "LangGraph, Python, Rust, Kafka"


def test_fill_missing_never_writes_a_skill_the_candidate_does_not_have():
    from app import tailor
    from app.config import MASTER_CV
    from app.master import Master
    m = Master(MASTER_CV)
    slots = {}
    assert tailor.fill_missing(m, slots, [{"term": "Golang", "importance": 3, "have": False, "aliases": []}],
                               ["Golang"], []) == []
    assert slots == {}


def test_a_phrase_the_posting_does_not_write_is_not_counted():
    jd = "We need Python. You will evaluate model output."
    got = tailor._clean_terms([{"term": "Python"}, {"term": "model evaluation"}, {"term": "Kafka"},
                               {"term": "python"}], jd)
    assert [k["term"] for k in got] == ["Python"]


@pytest.mark.parametrize("term,cv", [
    ("cloud native architectures", "Docker, Kubernetes"), ("JavaScript", "TypeScript"),
    ("vector search", "FAISS"), ("RESTful APIs", "REST APIs"), ("REST API", "REST APIs"),
    ("multi-agent", "multi agent"), ("Java", "JavaScript"),
])
def test_a_different_wording_is_a_miss(term, cv):
    assert not ats.keyword_hit({"term": term, "aliases": [cv]}, cv)


def test_line_wrapping_case_and_ligatures_do_not_hide_a_word():
    assert ats.exact("System Efficiency", "improving system\n   e\ufb03ciency by 40%")


def test_confirmed_skills_are_remembered_once(tmp_path, monkeypatch):
    from app import pipeline
    f = tmp_path / "extra.txt"
    f.write_text("# mine\nMCP")
    monkeypatch.setattr(pipeline, "EXTRA_SKILLS", f)
    assert pipeline.add_extras(["Node.js", "mcp", "# x", "", "Node.js"]) == ["Node.js"]
    assert pipeline.load_extras() == ["MCP", "Node.js"]


@pytest.mark.parametrize("code,words", [(402, "no credit"), (401, "API key")])
def test_a_billing_or_key_error_is_explained_and_not_retried(monkeypatch, code, words):
    import httpx
    calls = []
    monkeypatch.setattr(tailor, "DEEPSEEK_API_KEY", "k")
    monkeypatch.setattr(tailor.httpx, "post", lambda *a, **k: calls.append(1) or httpx.Response(code, request=httpx.Request("POST", "http://x")))
    with pytest.raises(RuntimeError, match=words):
        tailor.chat_json("hi")
    assert len(calls) == 1
