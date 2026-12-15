from pathlib import Path

import pytest

from app.config import MASTER_CV
from app.master import Master
from app.latexmap import to_plain, to_tex


def test_every_slot_round_trips_byte_for_byte():
    m = Master(MASTER_CV)
    for s in m.slots:
        assert to_tex(s.plain, s.protected, s.bar) == s.tex, s.id


def test_render_without_changes_is_identical_to_the_master():
    m = Master(MASTER_CV)
    assert m.render({s.id: s.plain for s in m.slots}) == m.raw


def test_expected_slots_are_found():
    m = Master(MASTER_CV)
    ids = [s.id for s in m.slots]
    assert "headline" in ids and "summary" in ids
    assert sum(i.startswith("exp:") for i in ids) >= 5
    assert sum(i.startswith("proj:") for i in ids) >= 5
    assert sum(i.startswith("skill:") for i in ids) == 5
    assert len(m.oss_lines) == 5


def test_changing_one_slot_changes_only_that_slot():
    m = Master(MASTER_CV)
    out = m.render({"summary": "A new **summary** with 50% & more_stuff."})
    assert r"A new \textbf{summary} with 50\% \& more\_stuff." in out
    assert out.replace(r"A new \textbf{summary} with 50\% \& more\_stuff.", m.slot("summary").tex) == m.raw


def test_oss_reorder_moves_whole_lines():
    m = Master(MASTER_CV)
    order = [1, 0, 2, 3, 4]
    out = m.render({}, oss_order=order)
    lines = [l for _, _, l in m.oss_lines]
    assert out.index(lines[1]) < out.index(lines[0])
    assert sorted(out.splitlines()) == sorted(m.raw.splitlines())


def test_escape_blocks_latex_injection():
    assert "\\input" not in to_tex("\\input{/etc/passwd}", [])
    assert to_tex("100% {x} #1", []) == r"100\% \{x\} \#1"
