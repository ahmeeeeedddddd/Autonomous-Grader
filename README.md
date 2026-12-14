# GradeAssist

GradeAssist is an AI-powered grading assistant for professors that assists with grading handwritten exams and multiple-choice questions. It includes confidence-weighted grading, OCR transcript inspection, rubric configuration, an interactive review queue, appeal handling, and class analytics.

The repository is structured as a monorepo containing the React frontend and a FastAPI backend service.

---

## Architecture Overview

```
GradeAssist/
â”œâ”€â”€ frontend/             # React + TypeScript + Vite + Tailwind CSS frontend
â”œâ”€â”€ backend/              # Python + FastAPI backend service (Tasks 1-13)
â”œâ”€â”€ docs/                 # Documentation & API Contract
â”‚   â””â”€â”€ API_CONTRACT.md   # Complete REST API specification
â””â”€â”€ README.md             # This file
```

- **Frontend**: Clean presentation and workflow UI. Does **not** contain any AI, OCR, or image processing logic. Communicates with the backend exclusively through a typed API abstraction layer.
- **Backend**: Built with Python and FastAPI. In production, it handles OCR, OpenCV image processing, and local LLM execution via Ollama.
- **API Layer**: The frontend supports two modes toggled by `VITE_API_MODE`:
  - `mock` (default): Runs offline against a mock dataset with zero external dependencies.
  - `live`: Sends HTTP requests to the backend REST API specified by `VITE_API_BASE_URL`.

---

## Frontend Setup

### Prerequisites
- Node.js (v18+ or v22+)
- npm (v9+)

### Installation & Running

1. Navigate to the frontend directory:
   ```bash
   cd frontend
   ```

2. Install dependencies:
   ```bash
   npm install
   ```

3. Environment Configuration (Optional):
   Copy `.env.example` to `.env` if you wish to change defaults:
   ```bash
   cp .env.example .env
   ```
   Variables:
   - `VITE_API_MODE`: `"mock"` (default) or `"live"`
   - `VITE_API_BASE_URL`: `"http://localhost:8000"` (default)

4. Start the development server:
   ```bash
   npm run dev
   ```

5. Run test suite:
   ```bash
   npm test
   ```

6. Production Build:
   ```bash
   npm run build
   ```

---

## Backend Setup

The backend (Task 13) is a FastAPI app with a SQLite database, a background grading-job runner and a client for the local Ollama model. It runs the whole pipeline (Tasks 2–12) on uploaded exam photos.

### Prerequisites
- Python 3.10+ (3.12 recommended)
- [Ollama](https://ollama.com) with a model pulled, e.g. `ollama pull qwen2.5:3b` (fits a 4 GB GPU)

### Running the Backend

1. Create a virtual environment and install requirements (from `backend/`):
   ```bash
   python -m venv venv
   .\venv\Scripts\Activate.ps1        # Windows PowerShell
   # source venv/bin/activate         # macOS/Linux
   pip install -r requirements-dev.txt   # runtime + pytest + matplotlib
   ```

2. Start Ollama, then the API:
   ```bash
   uvicorn app.main:app --port 8000
   ```
   Add `--host 0.0.0.0` to open it from a phone on the same Wi-Fi, and set `VITE_API_BASE_URL=http://<your-PC-IP>:8000` in `frontend/.env`.

3. Verify:
   - Health check: [http://localhost:8000/health](http://localhost:8000/health)
   - Swagger API docs: [http://localhost:8000/docs](http://localhost:8000/docs)
   - Local model status: [http://localhost:8000/api/v1/settings/ollama/status](http://localhost:8000/api/v1/settings/ollama/status)

### Configuration (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server |
| `OLLAMA_MODEL` | `qwen2.5:3b` | Default model (the professor can change it in Settings) |
| `GRADEASSIST_STORAGE_DIR` | `backend/storage` | Database, uploaded photos, masked pages, anonymizer mapping (gitignored) |
| `GRADEASSIST_DATABASE_URL` | SQLite file in the storage dir | Any SQLAlchemy URL |
| `GRADEASSIST_FAKE_MODELS` | off | `1` = offline mode: a keyword grader and ground-truth transcripts replace Ollama and handwriting recognition. For UI testing and demos without a GPU; **never** used for reported results. |
| `GRADEASSIST_RUN_SENSITIVITY` | on | Task 9 re-grading of unclear words (more model calls) |
| `GRADEASSIST_LLM_INJECTION_DETECTOR` | off | Add the model-based Task 7 detector on top of the rules |

Student names are kept only in `storage/anonymizer_mapping.json`; graders and reviewers see anonymous codes and name-masked page images.

### Tests

```bash
cd backend
python -m pytest tests -q
```
The API tests run fully offline (fake model and fake handwriting recognition injected through `create_app(settings, runtime)`).

---
## API Contract

Refer to [docs/API_CONTRACT.md](docs/API_CONTRACT.md) for the complete list of endpoints, request bodies, query parameters, and response schemas.
