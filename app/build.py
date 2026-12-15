"""Compile a .tex with Tectonic and read back the page count and text."""
import re
import shutil
import subprocess
from pathlib import Path

from app.config import MASTER_CV, TECTONIC


class CompileError(RuntimeError):
    pass


# Added to every CV as it is compiled, so that the PDF's text is searchable word for word:
# no ligatures (otherwise "efficiency" is stored as one "ffi" character) and no word split across lines.
ATS_PREAMBLE = r"""% ATS: plain letters, no hyphenation
\usepackage{fontspec}
\setsansfont{lmsans10}[Extension=.otf,UprightFont=*-regular,BoldFont=*-bold,ItalicFont=*-oblique,BoldItalicFont=*-boldoblique,Ligatures={TeX,NoCommon}]
\hyphenpenalty=10000 \exhyphenpenalty=10000 \emergencystretch=3em
% the indented Skills table is narrowed by its indent, so that a row which wraps stays inside the margin
\usepackage{etoolbox}
\AtBeginEnvironment{tabularx}{\ifvmode\addtolength{\textwidth}{-\parindent}\fi}
"""


def searchable(tex: str) -> str:
    if ATS_PREAMBLE in tex:
        return tex
    return tex.replace(r"\begin{document}", ATS_PREAMBLE + r"\begin{document}", 1)


def compile_tex(tex: str, out_dir: Path, stem: str) -> tuple[Path, Path, int, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    # assets the master refers to sit next to it
    for asset in MASTER_CV.parent.glob("*.png"):
        shutil.copy(asset, out_dir / asset.name)
    tex_path = out_dir / f"{stem}.tex"
    tex_path.write_text(searchable(tex), encoding="utf-8")
    proc = subprocess.run([TECTONIC, "--outdir", str(out_dir), str(tex_path)],
                          capture_output=True, text=True, timeout=240)
    pdf = out_dir / f"{stem}.pdf"
    if proc.returncode != 0 or not pdf.exists():
        raise CompileError((proc.stderr or proc.stdout)[-1500:])
    pages = int(re.search(r"Pages:\s+(\d+)", subprocess.run(
        ["pdfinfo", str(pdf)], capture_output=True, text=True).stdout).group(1))
    text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True).stdout
    return tex_path, pdf, pages, text
