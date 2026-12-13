# AI Study Assistant

Local, single-user study assistant: upload course material, get summaries and
cited explanations, chat with your documents, take quizzes, and run viva-style
cross-questioning. Built with FastAPI, React, SQLite, and NVIDIA NIM.

> **Privacy notice:** uploaded files are sent to NVIDIA's trial API. NVIDIA may
> record inputs and outputs to provide and improve the trial experience. Do not
> upload private or sensitive documents.

## Status

All phases are complete and the app runs end to end:

- Upload PDF, DOCX, PPTX, TXT, or Markdown (20 MB limit) with duplicate
  detection and background indexing (queued → processing → ready/failed).
- Cached, map-reduce summaries with page, slide, or section references.
- Beginner, exam-ready, and deep-dive explanations grounded in retrieved
  passages and shown with citations.
- Document chat with saved history, streamed answers, and per-answer sources.
- Quizzes with 5–20 multiple-choice, true/false, and short-answer questions;
  answers stay server-side until submission, then every question is graded with
  feedback, explanations, and a retry-from-misses flow.
- Adaptive viva with one question at a time, hints, skips, difficulty changes,
  and a final written report.
- Dashboard with real database numbers, score trend, topic mastery, weakest
  topics, study streak, recent activity, and local LLM usage logs.

## Requirements

- Python 3.11+ (this machine has 3.15; the code targets 3.11+)
- Node.js 20+ and npm
- An NVIDIA API key from <https://build.nvidia.com>

## Setup

### Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Create `backend/.env` from `backend/.env.example` and set:

```dotenv
NVIDIA_API_KEY=your-key-here
```

Check every configured model with one real call:

```powershell
python scripts/check_models.py
```

If a model fails, replace its ID with a model marked **Free Endpoint** on
build.nvidia.com, then rerun the check. Do not guess IDs. The free catalog
rotates.

Run the API:

```powershell
python -m uvicorn app.main:app --reload --port 8000
```

- API: <http://127.0.0.1:8000>
- Health: <http://127.0.0.1:8000/api/health>
- OpenAPI docs: <http://127.0.0.1:8000/docs>

Backend tests (no API key needed):

```powershell
python -m pytest
```

### Frontend

```powershell
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>. Vite proxies `/api` to the backend on port 8000.

If `npm` is not on PATH on this machine, use the absolute path:

```powershell
& "C:\Program Files\nodejs\npm.cmd" install
& "C:\Program Files\nodejs\npm.cmd" run dev
```

Frontend tests and production build:

```powershell
npm run test
npm run build
```

## Using the app

Open <http://localhost:5173> with the backend running.

1. **Library** — upload a document. Indexing runs in the background; the page
   polls until the status is `ready`. Re-uploading an identical file is a no-op.
   Scanned PDFs without an extractable text layer fail with a clear message.
2. **Study** — pick a document, generate its summary (cached afterwards), ask
   for an explanation in three styles, or chat with saved conversations. Answers
   cite page, slide, or section locators from the retrieved passages.
3. **Quiz** — choose a document (or all documents), topic, difficulty, question
   count, and types. Correct answers and explanations are only returned after
   submission. "Retry missed questions" builds a fresh quiz from the topics you
   missed.
4. **Viva** — start an oral exam, answer one question at a time, ask for a hint,
   skip, or end early to get the report. Difficulty adapts to your answers.
5. **Dashboard** — real counts, score trend, mastery by topic, study streak,
   recent activity, and per-model LLM usage.

Requests are limited to 30 per minute with 3 concurrent calls; retries use
exponential backoff and then the fallback model.

## Configuration

All settings live in `backend/.env` (see `.env.example`). Model IDs, rate limits,
chunk sizes, retrieval settings, storage paths, and CORS origins are
environment-driven. The backend binds to `127.0.0.1` and is not intended to be
exposed to a network.

## Project layout

```text
backend/app/{main.py, config.py, db.py, models/, schemas/, routers/, services/, llm/}
backend/{scripts/, tests/, requirements.txt, .env.example}
frontend/src/{pages/, components/, api/, hooks/, types/}
```

## Tests

- Backend: pytest, with the LLM mocked. No live API calls.
- Frontend: Vitest + Testing Library.
- A live model check is a separate manual step: `python scripts/check_models.py`.
