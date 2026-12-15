"""Plain text <-> the LaTeX the master CV uses, so a model can edit words, not markup."""
import re

# LaTeX snippet -> plain text. Order matters (longest first).
_TO_PLAIN = [
    (r" \,\textbar\, ", " | "),
    (r"\,\textbar\,", " | "),
    (r"\textbar{}", "|"),
    (r"$\rightarrow$", "→"),
    (r"$\times$", "×"),
    (r"$\cdot$", "·"),
    (r"$\star$", "★"),
    (r"\%", "%"),
    (r"\&", "&"),
    (r"\#", "#"),
    (r"\_", "_"),
    (r"\$", "$"),
    (r"---", "—"),
    (r"--", "–"),
]

_ESCAPES = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
            "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}

_UNICODE_TO_TEX = {"→": r"$\rightarrow$", "×": r"$\times$", "·": r"$\cdot$", "★": r"$\star$",
                   "—": "---", "–": "--", "‘": "'", "’": "'", "“": "``", "”": "''",
                   "…": "...", "\u00a0": " ", "•": r"$\cdot$"}

_TOKEN = re.compile(r"⟦(\d+)⟧")


def to_plain(tex: str) -> tuple[str, list[str]]:
    """LaTeX slot text -> (plain text, protected spans).

    ``\\textbf{x}`` becomes ``**x**``. Any other command (for example ``\\href{..}{..}``)
    is swapped for a ``⟦n⟧`` placeholder that ``to_tex`` puts back untouched.
    """
    protected: list[str] = []

    def stash(m: re.Match) -> str:
        protected.append(m.group(0))
        return f"⟦{len(protected) - 1}⟧"

    s = re.sub(r"\\href\{[^{}]*\}\{[^{}]*\}", stash, tex)
    s = re.sub(r"\\textbf\{([^{}]*)\}", lambda m: f"**{m.group(1)}**", s)
    for tex_form, plain in _TO_PLAIN:
        s = s.replace(tex_form, plain)
    # anything still starting with a backslash is a command we do not model: protect it
    s = re.sub(r"\\[A-Za-z]+\{[^{}]*\}|\\[A-Za-z]+", stash, s)
    return s, protected


def to_tex(plain: str, protected: list[str], bar: str = r"\textbar{}") -> str:
    """Plain text -> safe LaTeX (inverse of ``to_plain``)."""
    parts = re.split(r"(⟦\d+⟧)", plain)
    out = []
    for part in parts:
        m = _TOKEN.fullmatch(part)
        if m:
            idx = int(m.group(1))
            out.append(protected[idx] if idx < len(protected) else "")
            continue
        out.append(_escape_segment(part, bar))
    return "".join(out)


def _escape_segment(text: str, bar: str) -> str:
    # bold markers first so their content is escaped like everything else
    chunks = re.split(r"(\*\*[^*]+\*\*)", text)
    res = []
    for c in chunks:
        bold = c.startswith("**") and c.endswith("**") and len(c) > 4
        body = c[2:-2] if bold else c.replace("**", "")
        body = _escape_chars(body, bar)
        res.append(f"\\textbf{{{body}}}" if bold else body)
    return "".join(res)


def _escape_chars(text: str, bar: str) -> str:
    out = []
    for ch in text:
        if ch in _ESCAPES:
            out.append(_ESCAPES[ch])
        elif ch in _UNICODE_TO_TEX:
            out.append(_UNICODE_TO_TEX[ch])
        elif ch == "|":
            out.append(bar)
        elif ord(ch) < 128:
            out.append(ch)
        # any other non-ASCII character is dropped so the compile cannot break
    return "".join(out)
