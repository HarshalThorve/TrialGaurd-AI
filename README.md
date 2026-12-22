# TrialGuard AI
Clinical Trial Intelligence & Readiness Platform. A research-support prototype, **not** an eligibility decision system.
Synthetic patient data only.

## Run on Windows
Install Python 3.11 or newer from python.org (tick "Add python.exe to PATH"), unzip, then double-click **start.bat**.
The first run needs internet to install packages. Open http://127.0.0.1:8000. The interface is already built, so Node.js is not needed.

Manual equivalent (Command Prompt, inside `trialguard-ai\backend`):

    py -3 -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    copy .env.example .env
    .venv\Scripts\python.exe -m uvicorn app.main:app --port 8000

## Gemini key (optional)
Create a key in Google AI Studio, put `GEMINI_API_KEY=...` in `backend\.env`, restart. The key stays on the backend.
Without it, extraction uses a conservative local rule parser (age, HbA1c, BMI, eGFR) and everything else is left for a person.
AI summaries are unavailable without a key.

## Tests
    cd backend
    .venv\Scripts\python.exe -m pytest -q

## Changing the frontend (needs Node.js 20.19+ or 22.12+)
    cd frontend
    npm install
    npm run dev      (http://localhost:5173, with the backend running)
    npm run build    (updates what start.bat serves)

## Reset demo data
Stop the server and delete `backend\trialguard.db`.

## Five-minute judge demo
1. Command Center: figures come from the database.
2. Trial Scout: search "type 2 diabetes", status Recruiting. Open a trial, then Extract Criteria.
3. Criteria Translator: compare text with drafts, correct, tick Verified, Save.
4. Matching & Evidence: Run Matching, open the evidence matrix.
5. Human Review: record a decision.
6. Audit Trail: Verify integrity.

A real trial will usually give many "Needs review" results, because real criteria contain judgments the rules cannot make.
For a clean Match / Mismatch / Review contrast use **SAMPLE-T2D-001** (P001 match, P002 age, P003 missing HbA1c,
P004 excluded medicine, P005 missing date, P006 unknown unit). Use **SAMPLE-CKD-002** with P017 for an unsupported criterion.

## Design
    backend/app/engine/    deterministic three-state matcher (no AI)
    backend/app/services/  ClinicalTrials.gov, PubMed, Gemini, extraction, comparison
    backend/app/routers/   REST API (docs at /docs)
    frontend/src/          React + Vite + Tailwind

## Limits
- No authentication. The reviewer selector is for demonstration; run on your own machine only.
- Medicine, condition and diagnosis matching is by wording. There is no medical terminology or drug dictionary.
- The audit hash chain detects edits to events, but not removal of the newest events or a full rewrite by someone with database access.
- Protocol comparison works on plain text; its structured labels cover simple patterns only.
- Removing a criterion while verifying means it is no longer checked. Removals are logged.
