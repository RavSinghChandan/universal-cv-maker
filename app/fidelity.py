"""Proves that a tailored CV keeps the exact format of the master CV.

Two independent checks run on every CV, and a CV that fails either is never delivered:

1. LaTeX: with the few text slots masked (headline, summary, bullets, skill rows) the tailored
   .tex must be identical to the master .tex, byte for byte. That covers the preamble, fonts,
   spacing, header, contact line, job headings, dates, education, links and section order.
2. PDF: the finished PDF is compared with the PDF of the master itself: page size, the set of
   fonts, the left and right margins, and where each section heading starts. A headline that
   wraps to a second line, or a section that moved sideways, shows up here.
"""
import hashlib
import re
import subprocess
import tempfile
from pathlib import Path

from app.build import compile_tex

HEADINGS = (("Summary",), ("Education",), ("Experience",), ("AI", "Projects"), ("Open", "Source"), ("Skills",))
TOL = 1.0        # points
SQUEEZE = 6.0    # points a full page may tighten the space under the header


def skeleton(tex: str) -> str:
    """The .tex with every text slot replaced by a placeholder."""
    t = re.sub(r"(\{\\normalsize\\color\{primary\} ).+?(\}\\\\\[2pt\])", r"\1<HEADLINE>\2", tex)
    t = re.sub(r"(\\section\{Summary\}\n\n\\noindent ).+?(\n\n\\section)", r"\1<SUMMARY>\2", t, flags=re.S)
    t = re.sub(r"(?m)^(\\resumeitem\{).*(\}\n?)$", r"\1<ITEM>\2", t)
    t = re.sub(r"(?m)^(\\textbf\{[^}]+\} & ).*?( \\\\(?:\[1pt\])?)$", r"\1<SKILLS>\2", t)
    # the number of Open Source bullets may shrink (to make room); everything around them may not change
    return re.sub(r"(\\section\{Open Source\}.*?\\begin\{projectitems\}\n)(?:\\resumeitem\{<ITEM>\}\n){2,}",
                  r"\1\\resumeitem{<ITEMS>}\n", t, flags=re.S)


def tex_problems(master_tex: str, tex: str) -> list[str]:
    a, b = skeleton(master_tex).splitlines(), skeleton(tex).splitlines()
    if a == b:
        return []
    out = []
    for i, (x, y) in enumerate(zip(a, b), 1):
        if x != y:
            out.append(f"line {i} differs outside the text slots: master {x[:70]!r} / tailored {y[:70]!r}")
            if len(out) >= 3:
                break
    if len(a) != len(b):
        out.append(f"the layout has {len(b)} lines, the master has {len(a)}")
    return out


def _run(cmd: list[str]) -> str:
    return subprocess.run(cmd, capture_output=True, text=True).stdout


def signature(pdf: Path) -> dict:
    """Page size, fonts, margins and the start of each section heading of a PDF."""
    info = _run(["pdfinfo", str(pdf)])
    size = re.search(r"Page size:\s+(.+?) pts", info)
    fonts = sorted({re.sub(r"\d+$", "", re.sub(r"^[A-Z]{6}\+", "", line.split()[0]).split("-")[0]) for line in _run(["pdffonts", str(pdf)]).splitlines()[2:] if line.strip()})
    words = [(m.group(5), float(m.group(1)), float(m.group(2)), float(m.group(3)))
             for m in re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>',
                                  _run(["pdftotext", "-bbox", str(pdf), "-"]))]
    heads = {}
    names = [w[0] for w in words]
    for h in HEADINGS:
        for i in range(len(names) - len(h) + 1):
            if tuple(names[i:i + len(h)]) == h:
                heads[" ".join(h)] = (round(words[i][1], 1), round(words[i][2], 1))
                break
    return {
        "size": size.group(1) if size else "", "fonts": fonts,
        "left": round(min(w[1] for w in words), 1), "right": round(max(w[3] for w in words), 1),
        "heads": heads, "order": [k for k, _ in sorted(heads.items(), key=lambda kv: kv[1][1])],
    }


_MASTER_SIG: dict[str, dict] = {}


def master_signature(master_tex: str) -> dict:
    """Compile the master once per content and remember what its PDF looks like."""
    key = hashlib.sha256(master_tex.encode()).hexdigest()
    if key not in _MASTER_SIG:
        with tempfile.TemporaryDirectory() as d:
            _, pdf, _, _ = compile_tex(master_tex, Path(d), "master")
            _MASTER_SIG[key] = signature(pdf)
    return _MASTER_SIG[key]


def pdf_problems(m: dict, g: dict) -> list[str]:
    out = []
    if g["size"] != m["size"]:
        out.append(f"page size {g['size']} instead of {m['size']}")
    if not set(g["fonts"]) <= set(m["fonts"]):     # fewer is fine: a left-out bullet may have been the only user
        out.append(f"fonts {g['fonts']} instead of {m['fonts']}")
    if abs(g["left"] - m["left"]) > TOL or abs(g["right"] - m["right"]) > TOL:
        out.append(f"margins moved: left {g['left']} / right {g['right']} instead of {m['left']} / {m['right']}")
    if g["order"] != m["order"] or set(g["heads"]) != set(m["heads"]):
        out.append(f"sections {g['order']} instead of {m['order']}")
    for name, (x, _y) in m["heads"].items():
        if name in g["heads"] and abs(g["heads"][name][0] - x) > TOL:
            out.append(f"the {name} heading moved sideways ({g['heads'][name][0]} instead of {x})")
    if "Summary" in m["heads"] and "Summary" in g["heads"]:
        moved = g["heads"]["Summary"][1] - m["heads"]["Summary"][1]
        # lower means a taller header; a few points higher is only TeX tightening the spacing of a full page
        if moved > TOL or moved < -SQUEEZE:
            out.append("the header block is taller or shorter than in your master (a headline that wraps to two lines?)")
    return out


def check(master_tex: str, tex: str, pdf: Path) -> dict:
    """``identical`` is True only when both checks pass; ``problems`` says what differs."""
    problems = tex_problems(master_tex, tex) + pdf_problems(master_signature(master_tex), signature(pdf))
    return {"identical": not problems, "problems": problems,
            "checked": ["layout source outside the text slots", "page size", "fonts", "margins",
                        "section order and position", "header height"]}


def overflow_words(master_tex: str, pdf: Path) -> list[str]:
    """Words that stick out past the master's right margin (a bullet whose last word does not fit)."""
    right = master_signature(master_tex)["right"]
    return [m.group(2) for m in re.finditer(r'xMax="([\d.]+)" yMax="[\d.]+">(.*?)</word>',
                                           _run(["pdftotext", "-bbox", str(pdf), "-"])) if float(m.group(1)) > right + TOL]
