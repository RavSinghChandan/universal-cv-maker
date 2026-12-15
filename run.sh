#!/usr/bin/env bash
# Starts the Universal CV Maker on http://localhost:8765
set -euo pipefail
cd "$(dirname "$0")"
# tectonic, pdfinfo and pdftotext live here on a Mac with Homebrew
export PATH="/opt/homebrew/bin:$PATH"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi
[ -f .env ] || { echo "Create .env with DEEPSEEK_API_KEY=... (see .env.example)"; exit 1; }
for tool in tectonic pdftotext pdfinfo; do
  command -v "$tool" >/dev/null || { echo "Missing '$tool'. Mac: brew install tectonic poppler"; exit 1; }
done
if [ ! -f master_cv.tex ] && [ -z "${MASTER_CV:-}" ]; then
  echo "No master_cv.tex yet: using the sample CV. Copy examples/sample_master_cv.tex to master_cv.tex and put your own details in it."
fi
echo "Open http://localhost:8765"
exec .venv/bin/uvicorn app.main:app --port 8765
