import pytest

from app import pipeline, tailor


def model(answer):
    """A fake model that answers all three kinds of call from one canned answer."""
    def chat(prompt, retries=2, system=None):
        if system == tailor.TERMS_SYSTEM:
            return {"terms": answer.get("keywords", []), "fixed": []}
        if system == tailor.JUDGE_SYSTEM:
            return {"supported": answer.get("supported", [])}
        if system == tailor.ADVISE_SYSTEM:
            return {"advice": []}
        return answer
    return chat


@pytest.fixture(autouse=True)
def terms_cache(tmp_path_factory, monkeypatch):
    monkeypatch.setattr(pipeline, "TERMS_DIR", tmp_path_factory.mktemp("terms"))
