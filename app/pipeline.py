"""One request: job description in, tailored one-page PDF out."""
import hashlib
import json
import re
import shutil
import tempfile
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from app import ats, fidelity, tailor
from app.build import compile_tex
from app.config import EXTRA_SKILLS, MASTER_CV, MAX_CVS, OUTPUT_DIR, ROOT
from app.latexmap import to_plain
from app.master import Master

# The CV is reworked until this share of the requirements you really have is covered.
# 100 is the default; 99 and 98 stop earlier, with fewer rewrites.
TARGETS = (100, 99, 98)
DEFAULT_TARGET = TARGETS[0]
MAX_ROUNDS = 2      # rewrites by the model; what is still missing after them is placed by code
MAX_OSS_DROPPED = 3   # Open Source bullets that may be left out when the job's phrases need the space


def load_extras() -> list[str]:
    if not EXTRA_SKILLS.exists():
        return []
    return [l.strip() for l in EXTRA_SKILLS.read_text().splitlines()
            if l.strip() and not l.strip().startswith("#")]


TERMS_DIR = ROOT / "data" / "jd_terms"


def add_extras(skills: list[str]) -> list[str]:
    """Remember skills the candidate has declared as really theirs. Returns the ones that were new."""
    known = {s.lower() for s in load_extras()}
    added = []
    for raw in skills:
        s = re.sub(r"\s+", " ", str(raw)).strip()
        if s and not s.startswith("#") and len(s) <= 80 and s.lower() not in known:
            known.add(s.lower())
            added.append(s)
    if added:
        old = EXTRA_SKILLS.read_text() if EXTRA_SKILLS.exists() else ""
        EXTRA_SKILLS.write_text(old + ("" if not old or old.endswith("\n") else "\n") + "\n".join(added) + "\n")
    return added


def _terms_path(jd: str) -> Path:
    key = tailor.TERMS_SYSTEM + tailor.JUDGE_SYSTEM + jd
    return TERMS_DIR / (hashlib.sha256(key.encode()).hexdigest()[:20] + ".json")


def requirements(jd: str) -> dict:
    """The posting's phrases, remembered per posting so that a rebuild is measured against the same list."""
    path = _terms_path(jd)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return tailor.extract_terms(jd)


def remember_requirements(jd: str, asked: dict) -> None:
    if asked["terms"]:
        TERMS_DIR.mkdir(parents=True, exist_ok=True)
        _terms_path(jd).write_text(json.dumps(asked, ensure_ascii=False), encoding="utf-8")


def master_pdf_text() -> str:
    with tempfile.TemporaryDirectory() as d:
        return compile_tex(MASTER_CV.read_text(encoding="utf-8"), Path(d), "master")[3]


def slug(text: str, limit: int = 44) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    t = re.sub(r"[^A-Za-z0-9]+", "_", t).strip("_")
    if len(t) > limit:                      # cut at a word boundary, not mid-word
        t = t[:limit].rsplit("_", 1)[0] if "_" in t[:limit] else t[:limit]
    return t.strip("_") or "CV"


def short_title(role: str, words: int = 4) -> str:
    """The designation only, short: no brackets, location, team or level number ("Backend Engineer (Java) - Pay" -> Backend Engineer)."""
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", role)
    t = re.split(r"\s[-\u2013\u2014|@:/]\s|,|\s(?:at|for|in|with)\s", t, maxsplit=1)[0]
    parts = [w for w in t.split() if not re.fullmatch(r"(?i)[ivx]+|\d+|l\d+", w)]
    return " ".join(parts[:words]) or role


def years_of_experience(master: Master) -> str:
    """The total the CV itself states ("4+ years" -> "4Yrs"); empty if the CV does not state one."""
    m = re.search(r"(\d+)\+?\s*years", master.text_of("summary"))
    return f"{m.group(1)}Yrs" if m else ""


def owner_prefix(master: Master) -> str:
    """"Alex Morgan" -> "A_Morgan": first initial and last name, as printed at the top of the CV."""
    parts = slug(master.owner, 40).split("_")
    return f"{parts[0][0]}_{parts[-1]}" if len(parts) > 1 else parts[0]


def file_stem(company: str, role: str, years: str, owner: str | None = None) -> str:
    """Short download name: <F_Last>_<company>_<position>_<years>, e.g. A_Morgan_SAP_AI_Engineer_4Yrs."""
    owner = owner or owner_prefix(Master(MASTER_CV))
    return "_".join(p for p in (owner, slug(company, 14), slug(short_title(role, 3), 24), years) if p)


def place(master: Master, state: dict, keywords: list[dict], missing: list[str], extras: list[str],
          folder: Path, stem: str) -> dict | None:
    """Write as many of the missing phrases the candidate holds into the Skills rows as one page takes,
    most important first. Returns the fullest version that keeps the master's format, or None."""
    master_tex = MASTER_CV.read_text(encoding="utf-8")
    weight = {k["term"]: k["importance"] for k in keywords}
    def ranked(terms: list[str]) -> list[str]:
        # a phrase inside another wanted phrase is covered by writing the longer one
        terms = [t for t in terms if not any(o != t and ats.exact(t, o) for o in terms)]
        return sorted(terms, key=lambda t: (-weight.get(t, 2), -len(t)))
    original = master_pdf_text()
    from_master = [k["term"] for k in keywords if k["have"] and not ats.exact(k["term"], original)]
    full_order = state["oss_order"] or list(range(len(master.oss_lines)))

    def build(slots: dict, dropped: int):
        order = full_order[:len(full_order) - dropped]
        tex = master.render(slots, order)
        _, pdf, pages, text = compile_tex(tex, folder, stem)
        return order, tex, pdf, pages, text

    def attempt(base: dict, wanted: list[str], count: int) -> dict | None:
        slots = dict(base)
        tailor.fill_missing(master, slots, keywords, wanted[:count], extras)
        tightest = build(slots, MAX_OSS_DROPPED)
        if tightest[3] > 1:
            return None
        for dropped in range(MAX_OSS_DROPPED + 1):      # leave out as few bullets as will do
            order, tex, pdf, pages, text = tightest if dropped == MAX_OSS_DROPPED else build(slots, dropped)
            if pages == 1 and fidelity.check(master_tex, tex, pdf)["identical"]:
                return {"slots": slots, "oss_order": order, "result": ats.score(keywords, text)}
        return None

    def fullest(base: dict, wanted: list[str]) -> dict | None:
        everything = attempt(base, wanted, len(wanted))
        if everything:
            return everything
        best, low, high = None, 0, len(wanted) - 1
        while low <= high:                  # binary search: more phrases never take less space
            mid = (low + high) // 2
            got = attempt(base, wanted, mid)
            if got:
                best, low = got, mid + 1
            else:
                high = mid - 1
        return best

    # the model's wording first; the master's own (shortest) wording if that fits more of the job's phrases
    tries = [r for r in (fullest(state["slots"], ranked(missing)), fullest({}, ranked(from_master))) if r]
    return max(tries, key=lambda r: r["result"]["percent"], default=None)


def create_cv(company: str, role: str, jd: str, notes: str = "", target: int = DEFAULT_TARGET) -> dict:
    """``company`` and ``role`` may be empty: they are then read from the pasted posting.

    ``target`` is the ATS coverage to reach, one of ``TARGETS``: the tailoring rounds stop as soon as it is met."""
    if isinstance(target, bool) or target not in TARGETS:
        raise ValueError(f"The ATS target must be one of {', '.join(f'{t}%' for t in TARGETS)}.")
    company, role, jd = company.strip(), role.strip(), jd.strip()
    if len(jd) < 80:
        raise ValueError("Paste the whole job description (what you pasted is too short to tailor against).")
    if not company or not role:
        found = tailor.extract_job(jd)
        company, role = company or found["company"], role or found["role"]
    company, role = company or "Company", role or "Role"

    master = Master(MASTER_CV)
    extras = load_extras()
    _, allowed = tailor.vocabulary(master, extras)

    asked = requirements(jd)
    if not asked["terms"]:
        raise ValueError("No skills or requirements could be read from this text. Paste the job description itself.")
    original = master_pdf_text()
    keywords = tailor.classify(asked["terms"], "\n".join([original, *extras]), asked.setdefault("supported", {}))
    remember_requirements(jd, asked)
    before = ats.score(keywords, original)

    state = {"slots": {}, "oss_order": None, "notes": "", "dropped_skills": []}
    # the best one-page CV in the master's format so far; the master itself is the first
    best = (before["percent"], {}, None)
    rejected: dict[str, str] = {}
    feedback, rounds, tex_pages = "", 0, 1
    stem = file_stem(company, role, years_of_experience(master))
    folder = OUTPUT_DIR / f"{datetime.now():%Y-%m-%d_%H%M%S}_{slug(company, 24)}_{slug(role, 24)}"

    def remember():
        nonlocal best
        if (tex_pages == 1 and result["percent"] >= best[0]
                and fidelity.check(MASTER_CV.read_text(encoding="utf-8"), tex, pdf)["identical"]):
            best = (result["percent"], dict(state["slots"]), state["oss_order"])

    while rounds < MAX_ROUNDS:
        rounds += 1
        answer = tailor.chat_json(tailor.build_prompt(master, company, role, jd, notes, extras, allowed,
                                                      feedback, current=state["slots"], keywords=keywords))
        got = tailor.apply_answer(master, answer, extras, keywords)
        state["slots"].update(got["slots"])
        state["oss_order"] = got["oss_order"] or state["oss_order"]
        state["notes"] = got["notes"] or state["notes"]
        state["dropped_skills"] += got["dropped_skills"]
        rejected = got["rejected"]

        tex = master.render(state["slots"], state["oss_order"])
        tex_path, pdf, tex_pages, text = compile_tex(tex, folder, stem)
        result = ats.score(keywords, text)
        remember()

        problems = []
        if tex_pages > 1:
            problems.append("The CV is now more than one page. Shorten the longest bullets by about 10% "
                            "(keep every requirement phrase) so that it fits on one page.")
        for sid, why in rejected.items():
            problems.append(f"Slot {sid} was rejected: {why}. Return it again, fixed.")
        if result["missing"] and result["holdable_percent"] < target:
            problems.append("These requirements the candidate really has are still missing from the CV text: "
                            f"{result['missing']}. Mould the summary and the bullets where that work really happened "
                            "around these exact words (rephrase the narration; do NOT delete any skill or technology the CV already names).")
        if not problems:
            master_tex = MASTER_CV.read_text(encoding="utf-8")
            if not fidelity.check(master_tex, tex, pdf)["identical"]:
                over = fidelity.overflow_words(master_tex, pdf)
                problems.append("The layout does not match the master: " + (
                    f"these words run past the right margin: {over}. Reword or shorten the line that holds each of them "
                    "(a long unbreakable word such as OAuth/MCP at the end of a line), by a few words."
                    if over else "the headline must stay on one line and shorter than the master's."))
        if not problems:
            break
        feedback = "\n".join(problems)

    # a later round must not leave a worse or longer CV than an earlier one
    _, state["slots"], state["oss_order"] = best
    text = compile_tex(master.render(state["slots"], state["oss_order"]), folder, stem)[3]
    result = ats.score(keywords, text)
    # the model did not place everything: put the rest in by code, as far as one page takes it
    if result["missing"] and result["holdable_percent"] < target:
        placed = place(master, state, keywords, result["missing"], extras, folder, stem)
        if placed and placed["result"]["percent"] >= result["percent"]:
            state["slots"], state["oss_order"] = placed["slots"], placed["oss_order"]
    tex = master.render(state["slots"], state["oss_order"])
    tex_path, pdf, tex_pages, text = compile_tex(tex, folder, stem)
    result = ats.score(keywords, text)

    if tex_pages > 1:
        raise RuntimeError("Could not fit the tailored CV on one page; nothing was saved as final. "
                           "Try a shorter job description or fewer notes.")

    fmt = fidelity.check(MASTER_CV.read_text(encoding="utf-8"), tex, pdf)
    if not fmt["identical"]:
        raise RuntimeError("The tailored CV would not keep the exact format of your master CV, so it was not saved: "
                           + "; ".join(fmt["problems"][:3]))

    changes = []
    for s in master.slots:
        new = state["slots"].get(s.id)
        if new is not None and new.strip() != s.plain.strip():
            changes.append({"id": s.id, "section": s.kind, "where": (to_plain(s.key)[0] + (f" · bullet {s.id.rsplit(':', 1)[1]}" if s.kind in ("exp", "proj") else "")) if s.key else s.kind,
                            "before": s.plain, "after": new.strip()})
    warnings = [f"{sid}: kept your original wording ({why})" for sid, why in rejected.items()]
    warnings += [f"Skill not in your CV, left out: {d}" for d in dict.fromkeys(state["dropped_skills"])]
    left_out = len(master.oss_lines) - len(state["oss_order"] or master.oss_lines)
    if left_out:
        warnings.insert(0, f"To fit the job's phrases on one page, {left_out} open-source bullet(s) least relevant to this job were left out.")

    if result["holdable_percent"] < target:
        warnings.insert(0, f"Below the {target}% target after {rounds} rounds: these phrases do not fit "
                           f"on one page: {', '.join(result['missing'])}.")

    improve = tailor.advise([k for k in keywords if k["term"] in result["gaps"]], jd,
                            "\n".join([master_pdf_text(), *extras]))
    meta = {
        "company": company, "role": role, "created": datetime.now().isoformat(timespec="seconds"),
        "pdf": f"{stem}.pdf", "tex": f"{stem}.tex", "folder": folder.name, "pages": tex_pages,
        "ats": result, "ats_before": {"percent": before["percent"], "holdable_percent": before["holdable_percent"]},
        "keywords": keywords, "fixed": asked["fixed"], "improve": improve,
        "coverage": {"in_cv": len(result["found"]), "total": len(keywords)}, "notes": state["notes"],
        "changes": changes, "warnings": warnings, "rounds": rounds,
        "target": target, "target_met": result["holdable_percent"] >= target,
        "format": fmt, "jd": jd, "candidate_notes": notes,
    }
    (folder / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    prune()
    return meta


def _cv_folders() -> list:
    """Finished CV folders (the ones with a meta.json), newest first."""
    found = []
    for d in OUTPUT_DIR.glob("*/meta.json"):
        try:
            found.append((json.loads(d.read_text(encoding="utf-8"))["created"], d.parent))
        except (OSError, ValueError, KeyError):
            continue
    return [f for _, f in sorted(found, key=lambda x: (x[0], x[1].name), reverse=True)]


def prune(keep: int = MAX_CVS) -> list[str]:
    """Delete everything but the newest ``keep`` CVs, and leftovers of failed runs. Returns the removed names."""
    removed = []
    for d in _cv_folders()[keep:]:
        shutil.rmtree(d, ignore_errors=True)
        removed.append(d.name)
    for d in OUTPUT_DIR.glob("*"):   # a run that failed half way leaves a folder with no meta.json
        if d.is_dir() and not (d / "meta.json").exists() and time.time() - d.stat().st_mtime > 3600:
            shutil.rmtree(d, ignore_errors=True)
            removed.append(d.name)
    return removed


def delete(folder: str) -> bool:
    """Delete one CV by its folder name. False when there is no such CV."""
    d = OUTPUT_DIR / Path(folder).name
    if d.parent.resolve() != OUTPUT_DIR.resolve() or not (d / "meta.json").is_file():
        return False
    shutil.rmtree(d)
    return True


def history() -> list[dict]:
    out = []
    for d in _cv_folders():
        m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        out.append({k: m[k] for k in ("company", "role", "created", "folder", "pdf", "tex", "pages")}
                   | {"percent": m["ats"]["percent"], "holdable_percent": m["ats"]["holdable_percent"]})
    return out
