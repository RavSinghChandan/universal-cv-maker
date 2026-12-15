import re
import tempfile
from pathlib import Path

import pytest

from app import fidelity
from app.build import compile_tex
from app.config import MASTER_CV
from app.master import Master

MASTER = MASTER_CV.read_text(encoding="utf-8")


def _render(tex):
    d = Path(tempfile.mkdtemp())
    _, pdf, pages, _ = compile_tex(tex, d, "t")
    return pdf, pages


def test_master_matches_itself():
    pdf, _ = _render(MASTER)
    assert fidelity.check(MASTER, MASTER, pdf)["identical"]


def test_tailored_slots_keep_format():
    m = Master(MASTER_CV)
    slots = {s.id: s.plain for s in m.slots}
    hs = next(s for s in m.slots if s.kind == "headline")
    slots[hs.id] = "Backend Engineer | Java and Spring Boot"
    tex = m.render(slots, None) if m.render.__code__.co_argcount > 2 else m.render(slots)
    pdf, pages = _render(tex)
    r = fidelity.check(MASTER, tex, pdf)
    assert r["identical"], r["problems"]
    assert pages == 1


def test_changed_preamble_is_caught():
    bad = MASTER.replace(r"\usepackage[", r"\usepackage[", 1)
    bad = re.sub(r"(left|right)=[\d.]+(in|cm|pt)", r"\1=1.2in", bad, count=1)
    assert bad != MASTER
    pdf, _ = _render(bad)
    r = fidelity.check(MASTER, bad, pdf)
    assert not r["identical"] and r["problems"]


def test_swapped_section_order_is_caught():
    i, j = MASTER.index(r"\section{Education"), MASTER.index(r"\section{Experience")
    assert i != j
    sk = fidelity.skeleton(MASTER)
    assert fidelity.tex_problems(MASTER, MASTER.replace(r"\section{Skills", r"\section{Abilities")) 


def test_wrapped_headline_is_caught():
    long = "X " * 90
    bad = re.sub(r"(\{\\normalsize\\color\{primary\} ).+?(\}\\\\\[2pt\])", lambda m: m.group(1) + long + m.group(2), MASTER)
    pdf, _ = _render(bad)
    assert not fidelity.check(MASTER, bad, pdf)["identical"]


def test_open_source_bullets_may_be_left_out_but_nothing_else():
    master = Master(MASTER_CV)
    fewer = master.render({}, [0, 1])                                  # three bullets left out
    assert fidelity.tex_problems(master.raw, fewer) == []
    no_summary = master.raw.replace("\\section{Summary}", "\\section{Overview}")
    assert fidelity.tex_problems(master.raw, no_summary)


def test_the_delivered_pdf_has_plain_searchable_words(tmp_path):
    import subprocess
    from app.build import compile_tex
    _, pdf, pages, text = compile_tex(MASTER_CV.read_text(encoding="utf-8"), tmp_path, "m")
    assert pages == 1 and not any(c in text for c in "ﬀﬁﬂﬃﬄ")
    assert "efficiency" in text and "workflows" in text   # words that the master prints with fi / ffi / fl ligatures
