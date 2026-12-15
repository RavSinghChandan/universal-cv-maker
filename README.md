# Universal CV Maker

Paste a job description. Get your own CV, reworded for that job, on one page, with the exact layout of your master CV.

It changes **words only**. It never invents an employer, a date, a number, or a skill you do not have.

## What "ATS match" means here

An applicant tracking system looks for the job's words in your CV. This tool measures that strictly:

- A phrase counts only if it is in the PDF **exactly as the posting writes it**. "REST API" does not count for "RESTful APIs".
- **ATS match 100%** means every phrase of the posting that your own CV supports is in the PDF, word for word.
- **Job coverage** is the honest second number: how many of all the posting's phrases are in the CV. Skills you do not have are not added, so this is often lower. The page then lists each missing phrase under **Where to improve**, with why the job cares and a concrete way to close the gap.
- If you really do have a listed skill, tick it and the CV is rebuilt with it.
- The PDF is made searchable word for word: no ligatures ("efficiency" is never stored as one glyph) and no hyphenated line breaks.

Wording cannot meet "6 years of experience" or a degree requirement, and a one-page CV holds only so many extra phrases. The page tells you when that happens.

## Setup (macOS or Linux)

You need Python 3.11+, the [Tectonic](https://tectonic-typesetting.github.io/) LaTeX compiler, Poppler (`pdftotext`, `pdfinfo`), and a [DeepSeek](https://platform.deepseek.com) API key (a few dollars of credit goes a long way).

```bash
brew install tectonic poppler            # Linux: install tectonic from its site, then: apt install poppler-utils
git clone https://github.com/RavSinghChandan/universal-cv-maker.git
cd universal-cv-maker
cp .env.example .env                     # put your DEEPSEEK_API_KEY in .env
cp examples/sample_master_cv.tex master_cv.tex
./run.sh                                 # then open http://localhost:8765
```

Without a `master_cv.tex` it uses the bundled sample CV (a made-up person), so you can try it first.

## Make it your CV

`master_cv.tex` is your master CV. The app edits only the text inside these slots and copies everything else byte for byte:

- the headline and the Summary paragraph
- every `\resumeitem{...}` bullet (Experience, Projects, Open Source) and every Skills row

Open `master_cv.tex`, replace the sample person's details with yours, and **keep the structure**: the sections Summary, Education, Experience, Projects (`\section{Projects ...}` or `\section{AI Projects ...}`), Open Source and Skills, the `\jobheading{...}` lines, and the `\resumeitem` bullets. Add or remove bullets freely.

State your total experience in the Summary as "N+ years": the tool will never change that number.

Skills you really have but your CV does not list can go in `my_extra_skills.txt` (see `my_extra_skills.example.txt`).

## How it stays honest

- New numbers, a changed years total, seniority words in the headline, and any technology that is not in your CV or `my_extra_skills.txt` are rejected by code, and your original wording is put back.
- A phrase is written for you only when your CV already says it, or names a specific instance of it (AWS for "cloud platforms"). Named technologies are never inferred: AWS does not give you GCP.
- The finished PDF is compared with your master: page size, fonts, margins, section order. A CV that does not keep your format is not saved.
- Only the newest 3 CVs are kept in `outputs/`.

## Privacy

The job description and your CV text are sent to DeepSeek to rewrite and check it. Your contact details are not part of the editable slots. Everything else stays on your machine. `master_cv.tex`, `.env`, `outputs/` and `my_extra_skills.txt` are git-ignored: keep your real CV out of any public fork.

## Tests

```bash
.venv/bin/python -m pytest -q tests
```

They run offline with a fake model.

## Licence

MIT
