import json
import re
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import pipeline
from app.build import CompileError
from app.config import OUTPUT_DIR, ROOT

app = FastAPI(title="Universal CV Maker")
pipeline.prune()   # on start-up, drop anything beyond the newest few


class Job(BaseModel):
    jd: str                 # the whole pasted posting
    company: str = ""       # optional: read from the posting when empty
    role: str = ""
    notes: str = ""
    target: Literal[100, 99, 98] = pipeline.DEFAULT_TARGET   # ATS coverage to reach; 100 unless you pick 99 or 98


@app.post("/api/generate")
def generate(job: Job):
    try:
        return pipeline.create_cv(job.company, job.role, job.jd, job.notes, job.target)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except CompileError as e:
        raise HTTPException(500, f"LaTeX did not compile:\n{e}")
    except RuntimeError as e:
        raise HTTPException(502, str(e))


class Skills(BaseModel):
    skills: list[str]      # skills from the posting that the candidate declares are really theirs


@app.post("/api/skills")
def add_skills(body: Skills):
    return {"added": pipeline.add_extras(body.skills)}


@app.get("/api/history")
def history():
    return pipeline.history()


@app.delete("/api/cv/{folder}")
def delete_cv(folder: str):
    if not pipeline.delete(folder):
        raise HTTPException(404, "No such CV")
    return {"deleted": folder, "history": pipeline.history()}


@app.get("/api/cv/{folder}")
def cv_meta(folder: str):
    p = _safe(folder) / "meta.json"
    if not p.exists():
        raise HTTPException(404)
    return json.loads(p.read_text(encoding="utf-8"))


@app.get("/files/{folder}/{name}")
def files(folder: str, name: str, download: bool = False):
    p = _safe(folder) / Path(name).name
    if not p.exists() or p.suffix not in {".pdf", ".tex"}:
        raise HTTPException(404)
    # CVs saved under the old naming are renamed as they are downloaded
    download_name = p.name
    meta_path = p.parent / "meta.json"
    if download and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("company") and meta.get("role"):
            years = re.search(r"_(\d+Yrs)$", p.stem)
            download_name = pipeline.file_stem(meta["company"], meta["role"], years.group(1) if years else "") + p.suffix
    return FileResponse(p, filename=download_name if download else None,
                        media_type="application/pdf" if p.suffix == ".pdf" else "text/plain")


def _safe(folder: str) -> Path:
    p = (OUTPUT_DIR / Path(folder).name).resolve()
    if OUTPUT_DIR.resolve() not in p.parents:
        raise HTTPException(404)
    return p


app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="static")
