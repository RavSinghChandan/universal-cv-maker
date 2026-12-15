"""Asks the model for new wording of the editable slots, then checks every answer.

The model edits words only. Code then rejects anything that would make the CV untrue
(new numbers, new seniority, new technologies it has no basis for, a changed experience
total) and puts the master's own text back for that slot.
"""
import json
import re
import time

import httpx

from app import ats
from app.config import DEEPSEEK_API_KEY, DEEPSEEK_MODEL, DEEPSEEK_URL
from app.master import Master

SYSTEM = """You tailor one existing CV to one job so it passes ATS keyword screening and reads well to a recruiter.
You change WORDS ONLY, inside the slots you are given. You never add content that is not already true of the candidate.

Hard rules:
1. TRUTH. Use only facts in the slots, the read-only context, and the candidate's extra-skills list. Never invent employers, titles, dates, metrics, tools, or outcomes. Never change a number (percentages, counts, years of experience, 500K+, and so on). Never write a different total of experience than the one the summary states.
2. MIRROR THE JOB. Use the job description's exact terms (spelled the way the job spells them) wherever the candidate truly did that work or the extra-skills list says so; every phrase in requirements_to_include must appear in the CV text copied letter for letter (same plural, same hyphens, same word order); "RESTful APIs" is not satisfied by "REST API". Never write any phrase listed in never_write. Reframe real work in the job's language; lead with what matters most to this job.
3. HEADLINE. Name the target role in the job's own words plus 2-3 specialties from the job. Never add seniority words (Senior, Lead, Principal, Staff, Manager, Director, Architect) and never name an employer.
4. SKILLS rows: reorder so the job's skills come first, and you may rewrite the row, but every item must already appear in the allowed-skills list you are given. NEVER remove a skill the row already has (only reorder it): the master's skills stay. Keep each row on one line.
5. LAYOUT. Every slot has max_chars; stay at or under it. Return every slot id you were given, with the same count of bullets. Keep **bold** markers where the original has them (use ** around the words, nothing else). Keep any placeholder like ⟦0⟧ exactly where it is. No new line breaks, no markdown, no emoji, no bullets inside a slot.
6. ATS HYGIENE. Plain words, standard terms, spell out an acronym once if the job does ("Retrieval-Augmented Generation (RAG)"). No tables, no symbols other than the ones already in the slot.
7. WORK, DO NOT COPY. Rewrite the summary, the skills rows and every bullet that can honestly be put in the job's language. Leave a slot as it is only when it already reads in the job's terms. A slot you return unchanged is a missed chance.
8. NEW KEYWORDS GO INTO THE NARRATION. A job term the candidate really has but the CV does not yet say is worked into the summary and into the bullets where the real work happened (mould the sentence around the job's term), never by deleting existing skills or by adding a bare word to a skills row. Keep every existing technology the bullet names unless the max_chars forces a shorter phrasing of the same facts.
9. oss_order: a permutation of the Open Source bullet numbers, most relevant to this job first. Do not rewrite those bullets.

Return ONE JSON object and nothing else:
{
 "slots": { "<slot id>": "<new text>" },
 "oss_order": [int],
 "notes": "<two sentences: what you emphasised for this job and what the job asks for that the candidate does not have>"
}"""


def _limits(master: Master) -> dict:
    out = {}
    for s in master.slots:
        cap = len(s.plain)
        if s.kind == "headline":
            cap += 24
        elif s.kind == "summary":
            cap = int(cap * 1.04)
        elif s.kind == "skill":
            cap = int(cap * 1.12)
        else:
            cap = int(cap * 1.10)
        out[s.id] = cap
    return out


def build_prompt(master: Master, company: str, role: str, jd: str, notes: str,
                 extras: list[str], allowed_skills: list[str], feedback: str = "",
                 current: dict | None = None, keywords: list[dict] | None = None) -> str:
    current = current or {}
    slots = {s.id: {"text": current.get(s.id, s.plain), "max_chars": _limits(master)[s.id]}
             for s in master.slots}
    payload = {
        "target": {"company": company, "role": role, "notes_from_candidate": notes},
        "read_only_context": {"employers": master.context,
                              "open_source_bullets": dict(enumerate(master.oss_plain()))},
        "extra_skills_candidate_really_has": extras,
        "requirements_to_include": [k["term"] for k in keywords or [] if k["have"]],
        "never_write": [k["term"] for k in keywords or [] if not k["have"]],
        "allowed_skill_items": allowed_skills,
        "slots": slots,
    }
    msg = (f"JOB DESCRIPTION:\n{jd.strip()[:8000]}\n\nCV DATA:\n"
           f"{json.dumps(payload, ensure_ascii=False, indent=1)}")
    if feedback:
        msg += f"\n\nFIX THESE FROM YOUR LAST ANSWER, KEEP EVERYTHING ELSE:\n{feedback}"
    return msg


EXTRACT_SYSTEM = """You read a pasted job posting (it may include page chrome such as menus, 'Apply now', cookie text).
Return ONE JSON object: {"company": str, "role": str}.
company = the hiring company's name as the posting writes it ("" if the posting truly never names it).
role = the job title as the posting writes it, without the location, level codes like "(L5)" or requisition numbers.
Never guess from outside the text."""


def extract_job(text: str) -> dict:
    """Find the company and the role in a pasted posting."""
    head = text.strip()[:6000]
    out = chat_json(head, system=EXTRACT_SYSTEM)
    clean = lambda v: re.sub(r"\s+", " ", str(v or "")).strip()[:80]
    return {"company": clean(out.get("company")), "role": clean(out.get("role"))}


ADVISE_SYSTEM = """You are a frank career coach. A candidate's CV was matched against a job posting; these phrases of the posting are NOT supported by the CV.
For each phrase say, in one short sentence each:
- why: why the job cares about it (use the posting's own context);
- how: the most direct honest way for THIS candidate to close the gap, using only what the CV text shows they already do (for example: "You use PostgreSQL: if you write SQL, add SQL to your skills", or "Build a small pipeline on Databricks and add it as a project"). Never suggest claiming something the CV does not support.
Return ONE JSON object: {"advice": [{"phrase": str, "why": str, "how": str}]} with the phrases exactly as given."""


def advise(gaps: list[dict], jd: str, cv_text: str) -> list[dict]:
    """Why each missing phrase matters and how to close it. Never fatal: the CV does not depend on it."""
    if not gaps:
        return []
    top = sorted(gaps, key=lambda k: -k["importance"])[:30]
    try:
        answer = chat_json(f"JOB POSTING:\n{jd.strip()[:6000]}\n\nCV TEXT:\n{cv_text}\n\nMISSING PHRASES:\n"
                           f"{json.dumps([k['term'] for k in top])}", system=ADVISE_SYSTEM)
    except RuntimeError:
        answer = {}
    said = {str(x.get("phrase", "")).lower(): x for x in answer.get("advice") or [] if isinstance(x, dict)}
    out = []
    for k in sorted(gaps, key=lambda k: -k["importance"]):
        a = said.get(k["term"].lower(), {})
        out.append({"phrase": k["term"], "importance": k["importance"],
                    "why": str(a.get("why") or "The job asks for it and your CV does not show it."),
                    "how": str(a.get("how") or "")})
    return out


BILLING = {402: "DeepSeek has no credit left on this account. Top up at platform.deepseek.com (Top up), then click Create CV again.",
           401: "DeepSeek rejected the API key. Check DEEPSEEK_API_KEY in universal-cv-maker/.env."}


def chat_json(prompt: str, retries: int = 2, system: str | None = None) -> dict:
    if not DEEPSEEK_API_KEY:
        raise RuntimeError("DEEPSEEK_API_KEY is not set. Put it in universal-cv-maker/.env")
    last = None
    for attempt in range(retries + 1):
        try:
            r = httpx.post(
                DEEPSEEK_URL,
                headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"},
                json={"model": DEEPSEEK_MODEL, "temperature": 0 if system else 0.2,
                      "response_format": {"type": "json_object"},
                      "messages": [{"role": "system", "content": system or SYSTEM},
                                   {"role": "user", "content": prompt}]},
                timeout=180,
            )
            if r.status_code in BILLING:   # retrying cannot help: say what to do
                raise RuntimeError(BILLING[r.status_code])
            r.raise_for_status()
            return json.loads(r.json()["choices"][0]["message"]["content"])
        except (httpx.HTTPError, json.JSONDecodeError, KeyError) as e:
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"The model did not answer: {last}")


# ---------------------------------------------------------------- what the posting asks for
TERMS_SYSTEM = """You list the skill phrases an applicant tracking system, or a recruiter searching for words, would match a CV against in one job posting.
A skill phrase is something a candidate could list under Skills or name as their experience: a programming language, tool, framework, library, platform, cloud service, protocol, method, technique, architecture, engineering practice, domain, or a named professional skill (for example "problem solving", "stakeholder management"). List every one, including the preferred and nice-to-have parts.
Rules:
- Copy each phrase character for character from the posting. Never rephrase, pluralise or merge.
- One thing per phrase, 1 to 4 words. Split lists and brackets: "cloud platforms (AWS, GCP)" is "cloud platforms", "AWS", "GCP".
- NEVER list: a lone verb (design, develop, deploy, ensure, analyze, collaborate, monitor, maintain); a generic word that names no skill (tools, logs, systems, solutions, performance, infrastructure, platforms, script); job titles of colleagues; the job title; the company's name, its own products' marketing or its "About us" section; benefits; location; equal-opportunity text; years of experience; degrees.
Return ONE JSON object: {"terms": [{"term": str, "importance": 1|2|3}], "fixed": [str]}
importance: 3 required, 2 a main duty, 1 nice to have. fixed = the posting's sentences, copied exactly, that demand a number of years, a degree, a certificate, a work permit or a location."""

JUDGE_SYSTEM = """You check claims for truth before they are printed on a CV. You get CV text and job phrases.
A phrase is supported ONLY if the CV states the same thing in other words, or names a specific instance of the general phrase (AWS supports "cloud platforms"; CI/CD supports "deployment pipelines"; FAISS supports "vector search").
A named technology, product, vendor, language or platform is NEVER supported by a different name: AWS does not support GCP or Azure; "LLM APIs" does not support OpenAI or Claude; TypeScript does not support Node.js; "LLMs" does not support Transformers.
Related but different is NOT supported: "agentic AI" does not support "conversational AI" or chatbots; using an LLM does not support "fine-tuning"; building software alone does not support working with "product managers". When in doubt, leave it out.
Return ONE JSON object: {"supported": [{"phrase": str, "evidence": str, "named": bool}]} where evidence is copied exactly from the CV text, and named is true if the phrase is the proper name of a technology, product, vendor, language or platform."""


def _clean_terms(raw: list, jd: str) -> list[dict]:
    """Keep only phrases that really are in the posting, once each."""
    out, seen = [], set()
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        term = re.sub(r"\s+", " ", str(item.get("term") or "")).strip(" .,;:")
        if not term or term.lower() in seen or len(term) > 80 or not ats.exact(term, jd):
            continue
        seen.add(term.lower())
        imp = item.get("importance")
        out.append({"term": term, "importance": imp if imp in (1, 2, 3) else 2})
    return out


def extract_terms(jd: str) -> dict:
    """Every phrase of the posting a CV should match, checked twice: {"terms": [...], "fixed": [...]}."""
    jd = jd.strip()[:12000]
    first = chat_json(jd, system=TERMS_SYSTEM)
    terms = _clean_terms(first.get("terms"), jd)
    again = chat_json(f"{jd}\n\nALREADY LISTED:\n{json.dumps([t['term'] for t in terms])}\n\n"
                      "Return only the phrases that were missed.", system=TERMS_SYSTEM)
    terms = _clean_terms(terms + _clean_terms(again.get("terms"), jd), jd)
    fixed = [s for s in (first.get("fixed") or []) if isinstance(s, str) and ats.exact(s.strip(" ."), jd)]
    return {"terms": terms, "fixed": fixed}


def classify(terms: list[dict], cv_text: str, known: dict | None = None) -> list[dict]:
    """Which phrases may truthfully be written: those the CV or extra skills already say, and those the judge
    can point to evidence for. The evidence must be in the CV text, or the phrase is not held.
    ``known`` holds the judge's earlier verdicts for this posting ("" = not supported); it is updated, so that
    a rebuild never changes its mind about a phrase."""
    out = [dict(t, have=ats.present(t["term"], cv_text), basis="") for t in terms]
    known = {} if known is None else known
    # a single capitalised word is a name (GCP, JavaScript): the CV must say it, or the candidate must
    ask = [k["term"] for k in out if not k["have"] and k["term"] not in known
           and (" " in k["term"] or k["term"].islower())]
    if ask:
        answer = chat_json(f"CV TEXT:\n{cv_text}\n\nJOB PHRASES:\n{json.dumps(ask)}", system=JUDGE_SYSTEM)
        proof = {str(x.get("phrase", "")).lower(): str(x.get("evidence", ""))
                 for x in answer.get("supported") or [] if isinstance(x, dict) and not x.get("named")}
        known.update({t: proof.get(t.lower(), "").strip(" .") for t in ask})
    for k in out:
        evidence = known.get(k["term"], "")
        if not k["have"] and evidence and ats.exact(evidence, cv_text):
            k["have"], k["basis"] = True, evidence
    return out


# ---------------------------------------------------------------- guards
_NUM = re.compile(r"\d[\d,.]*\+?[%KkMm]?")
_YEARS = re.compile(r"(\d+)\s*\+?\s*years?", re.I)
_SENIOR = re.compile(r"\b(senior|sr\.?|lead|principal|staff|manager|director|architect|head of|vp)\b", re.I)
_PLACEHOLDER = re.compile(r"⟦\d+⟧")


def _nums(text: str) -> set[str]:
    return {n.rstrip(".,") for n in _NUM.findall(text)}


def check_slot(master: Master, slot, new: str, hold_false: list[str], vocab: set[str],
               master_text: str) -> str | None:
    """Return a reason to reject ``new`` for ``slot``, or None if it is fine."""
    if not isinstance(new, str) or not new.strip():
        return "empty"
    new = new.strip()
    if "\n" in new:
        return "line break"
    cap = ROW_MAX if slot.kind == "skill" else _limits(master)[slot.id] + 6
    if len(new) > cap:
        return f"too long ({len(new)} > {_limits(master)[slot.id]})"
    if len(_PLACEHOLDER.findall(new)) != len(_PLACEHOLDER.findall(slot.plain)):
        return "placeholder lost"
    if not _nums(new) <= _nums(master_text):
        return f"new numbers {sorted(_nums(new) - _nums(master_text))}"
    years = master.years
    for y in _YEARS.findall(new):
        if years and y != years:
            return "changed years of experience"
    if slot.kind == "summary" and years and f"{years}+ years" in slot.plain and f"{years}+ years" not in new:
        return f"dropped {years}+ years"
    if slot.kind == "headline" and _SENIOR.search(new) and not _SENIOR.search(slot.plain):
        return "seniority word in headline"
    low = ats._norm(new)
    for term in hold_false:
        if ats.present(term, new) and not ats.present(term, master_text):
            return f"claims '{term}' which is not in your CV or extra skills"
    return None


def _split_items(row: str) -> list[str]:
    return [i.strip() for i in re.split(r",(?![^()]*\))", row) if i.strip()]


def clean_skill_row(new: str, vocab: set[str]) -> tuple[str, list[str]]:
    kept, dropped = [], []
    for item in _split_items(new):
        key = ats._norm(re.sub(r"\s*\(.*?\)\s*", " ", item)).strip()
        base = ats._norm(item).strip()
        if base in vocab or key in vocab or any(ats.present(v, item) for v in vocab if len(v) > 3):
            kept.append(item)
        else:
            dropped.append(item)
    return ", ".join(kept), dropped


def keep_master_skills(master_row: str, new: str) -> str:
    """The master's skills are never deleted by tailoring: any the model left out goes back at the end of the row."""
    have = {ats._norm(i).strip() for i in _split_items(new)}
    lost = [i for i in _split_items(master_row) if ats._norm(i).strip() not in have]
    return ", ".join(_split_items(new) + lost)


def vocabulary(master: Master, extras: list[str]) -> tuple[set[str], list[str]]:
    items: set[str] = set()
    for s in master.slots:
        if s.kind == "skill":
            items |= {ats._norm(i).strip() for i in _split_items(s.plain)}
    items |= {ats._norm(e).strip() for e in extras}
    return items, sorted(items)


def apply_answer(master: Master, answer: dict, extras: list[str], keywords: list[dict] | None = None) -> dict:
    """Validate the model's answer. Returns accepted slot text and rejected reasons."""
    keywords = keywords or []
    held = [k["term"] for k in keywords if k["have"]]
    vocab, _ = vocabulary(master, extras + held)
    master_text = "\n".join([master.text_of(), *master.oss_plain(), *extras, *held])
    hold_false = [k["term"] for k in keywords if not k["have"]]

    accepted, rejected, dropped_items = {}, {}, []
    given = answer.get("slots") or {}
    for s in master.slots:
        new = given.get(s.id)
        if new is None:
            continue
        if s.kind == "skill" and isinstance(new, str):
            new, dropped = clean_skill_row(new, vocab)
            dropped_items += dropped
            new = keep_master_skills(s.plain, new)
        reason = check_slot(master, s, new, hold_false, vocab, master_text)
        if reason:
            rejected[s.id] = reason
        else:
            accepted[s.id] = new.strip()

    order = answer.get("oss_order")
    n = len(master.oss_lines)
    if not (isinstance(order, list) and sorted(order) == list(range(n))):
        order = None
    return {"slots": accepted, "rejected": rejected,
            "oss_order": order, "notes": str(answer.get("notes", "")), "dropped_skills": dropped_items}


ROW_ONE_LINE, ROW_MAX = 114, 342   # characters on one line of a Skills row, and on the three it may wrap to


def fill_missing(master: Master, slots: dict, keywords: list[dict], missing: list[str],
                 extras: list[str], row_max: int = ROW_MAX) -> list[str]:
    """Place skills the candidate really has, but the CV text still lacks, into a Skills row.

    This is code, not the model, so the target cannot depend on the model's luck. Only a requirement marked
    ``have`` is written, in the posting's exact words. No existing skill is ever dropped; a term with no room
    is left for the model to weave into a bullet. ``slots`` is changed in place; returns the terms placed."""
    rows = [sl for sl in master.slots if sl.kind == "skill"]
    if not rows:
        return []
    placed = []
    for term in missing:
        kw = next((k for k in keywords if k["term"] == term), None)
        if not kw or not kw.get("have"):
            continue
        spelling = kw["term"]
        cur = {r.id: slots.get(r.id, r.plain) for r in rows}
        # the row that already shares the most words with the term; ties go to the roomiest row
        words = set(re.findall(r"[a-z0-9]+", ats._norm(spelling)))
        def fit(r):
            overlap = len(words & set(re.findall(r"[a-z0-9]+", ats._norm(cur[r.id] + " " + r.key))))
            return (overlap, row_max - len(cur[r.id]))
        if any(ats.exact(spelling, slots.get(r.id, r.plain)) for r in rows):
            continue   # already there, for example inside a longer phrase placed just before
        ranked = sorted(rows, key=fit, reverse=True)
        need = len(spelling) + 2
        # first lines are filled before any row is made to wrap; nothing is ever deleted to make room
        row = next((r for cap in (min(ROW_ONE_LINE, row_max), row_max) for r in ranked if len(cur[r.id]) + need <= cap), None)
        if row:
            slots[row.id] = f"{cur[row.id]}, {spelling}"
            placed.append(term)
    return placed
