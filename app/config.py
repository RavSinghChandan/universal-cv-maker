import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The master CV (structure reference). Never modified by this app.


def _master_cv() -> Path:
    """MASTER_CV from the environment, else master_cv.tex next to the app, else the bundled sample."""
    if os.environ.get("MASTER_CV"):
        return Path(os.environ["MASTER_CV"])
    for candidate in (ROOT / "master_cv.tex",):
        if candidate.exists():
            return candidate
    return ROOT / "examples" / "sample_master_cv.tex"


MASTER_CV = _master_cv()
OUTPUT_DIR = ROOT / "outputs"
MAX_CVS = 3          # only the newest few CVs are kept; older ones are deleted automatically
EXTRA_SKILLS = ROOT / "my_extra_skills.txt"


def _load_env() -> None:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
DEEPSEEK_URL = os.environ.get("DEEPSEEK_URL", "https://api.deepseek.com/chat/completions")
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
TECTONIC = os.environ.get("TECTONIC") or shutil.which("tectonic") or "/opt/homebrew/bin/tectonic"
