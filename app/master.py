"""Reads the master CV and exposes the few text slots a tailored CV may change.

The master .tex is never written. Everything that is not a slot (preamble, fonts, spacing,
section order, header, contact line, job headings, dates, education, links) is copied
byte for byte into every tailored CV, so the layout cannot drift.
"""
import re
from dataclasses import dataclass
from pathlib import Path

from app.latexmap import to_plain, to_tex


@dataclass
class Slot:
    id: str            # e.g. "summary", "exp:Northwind Labs:0", "proj:SupportPilot:1"
    kind: str          # headline | summary | exp | proj | skill
    key: str           # company / project / skill label ("" for headline and summary)
    start: int
    end: int
    tex: str
    plain: str = ""
    protected: list = None

    def __post_init__(self):
        self.plain, self.protected = to_plain(self.tex)

    @property
    def bar(self) -> str:
        return r"\,\textbar\," if self.kind == "headline" else r"\textbar{}"


class Master:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.raw = self.path.read_text(encoding="utf-8")
        self.slots: list[Slot] = []
        self.oss_lines: list[tuple[int, int, str]] = []   # (start, end, line) of Open Source bullets
        self.context: dict[str, str] = {}                 # read-only 'title, dates' per employer / project
        self._parse()

    # ------------------------------------------------------------------ parsing
    def _add(self, id_, kind, key, start, end):
        self.slots.append(Slot(id_, kind, key, start, end, self.raw[start:end]))

    def _parse(self):
        raw = self.raw

        m = re.search(r"\{\\normalsize\\color\{primary\} (.+?)\}\\\\\[2pt\]", raw)
        if not m:
            raise ValueError("headline line not found in the master CV")
        self._add("headline", "headline", "", m.start(1), m.end(1))

        m = re.search(r"\\section\{Summary\}\n\n\\noindent (.+?)\n\n\\section", raw, re.S)
        if not m:
            raise ValueError("Summary section not found in the master CV")
        self._add("summary", "summary", "", m.start(1), m.end(1))

        for m in re.finditer(
            r"\\jobheading\{([^{}]*)\}\{([^{}]*)\}\{([^{}]*)\}\{[^{}]*\}\n\n\\begin\{jobitems\}\n(.*?)\\end\{jobitems\}",
            raw, re.S):
            self.context[m.group(1).strip()] = f"{m.group(2)}, {m.group(3)}"
            self._bullets("exp", m.group(1).strip(), m.start(4), m.group(4))

        proj_sec = re.search(r"\\section\{(?:AI )?Projects.*?\n(.*?)\n\\section\{Open Source\}", raw, re.S)
        if proj_sec:
            base = proj_sec.start(1)
            for m in re.finditer(
                r"\\noindent\\href\{[^{}]*\}\{\\textbf\{([^{}]+)\}\}.*?\n\n\\begin\{projectitems\}\n(.*?)\\end\{projectitems\}",
                proj_sec.group(1), re.S):
                self._bullets("proj", m.group(1).strip(), base + m.start(2), m.group(2))

        oss = re.search(r"\\section\{Open Source\}.*?\\begin\{projectitems\}\n(.*?)\\end\{projectitems\}", raw, re.S)
        if oss:
            pos = oss.start(1)
            for line in oss.group(1).splitlines(keepends=True):
                if line.startswith("\\resumeitem{"):
                    self.oss_lines.append((pos, pos + len(line), line))
                pos += len(line)

        sk = re.search(r"\\section\{Skills\}\n\n\\begin\{tabularx\}.*?\n(.*?)\\end\{tabularx\}", raw, re.S)
        if sk:
            pos = sk.start(1)
            for line in sk.group(1).splitlines(keepends=True):
                lm = re.match(r"\\textbf\{(.+?)\} & (.*?) \\\\(?:\[1pt\])?\n?$", line)
                if lm:
                    self._add(f"skill:{lm.group(1)}", "skill", lm.group(1), pos + lm.start(2), pos + lm.end(2))
                pos += len(line)

    def _bullets(self, kind, key, offset, body):
        pos, idx = offset, 0
        for line in body.splitlines(keepends=True):
            if line.startswith("\\resumeitem{") and line.rstrip("\n").endswith("}"):
                start = pos + len("\\resumeitem{")
                end = pos + len(line.rstrip("\n")) - 1
                self._add(f"{kind}:{key}:{idx}", kind, key, start, end)
                idx += 1
            pos += len(line)

    # ------------------------------------------------------------------ facts about the candidate
    @property
    def years(self) -> str | None:
        """The total years of experience the summary states ("4+ years" -> "4"), if it states one."""
        m = re.search(r"(\d+)\+?\s*years", self.text_of("summary"))
        return m.group(1) if m else None

    @property
    def owner(self) -> str:
        """The name at the top of the CV."""
        m = re.search(r"\\LARGE\\bfseries\\color\{primary\} ([^}\n]+)\}", self.raw)
        return m.group(1).strip() if m else "CV"

    # ------------------------------------------------------------------ views
    def slot(self, id_: str) -> Slot:
        return next(s for s in self.slots if s.id == id_)

    def text_of(self, kind=None) -> str:
        return "\n".join(s.plain for s in self.slots if kind in (None, s.kind))

    def oss_plain(self) -> list[str]:
        return [to_plain(l[len("\\resumeitem{"):].rstrip("\n")[:-1])[0] for _, _, l in self.oss_lines]

    # ------------------------------------------------------------------ render
    def render(self, new_plain: dict[str, str], oss_order: list[int] | None = None) -> str:
        """Return the master text with the changed slots replaced. Unchanged slots stay exact."""
        edits: list[tuple[int, int, str]] = []
        for s in self.slots:
            text = new_plain.get(s.id)
            if text is not None and text.strip() != s.plain.strip():
                edits.append((s.start, s.end, to_tex(text.strip(), s.protected, s.bar)))
        n = len(self.oss_lines)
        # a new order of the Open Source bullets; a shorter list leaves the others out to make room
        if (oss_order and len(set(oss_order)) == len(oss_order) and set(oss_order) <= set(range(n))
                and oss_order != list(range(n))):
            lines = [l for _, _, l in self.oss_lines]
            for i, (start, end, _) in enumerate(self.oss_lines):
                edits.append((start, end, lines[oss_order[i]] if i < len(oss_order) else ""))
        out = self.raw
        for start, end, new in sorted(edits, reverse=True):
            out = out[:start] + new + out[end:]
        return out
