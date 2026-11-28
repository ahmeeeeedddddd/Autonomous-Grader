# GradeAssist

GradeAssist is an AI-powered grading assistant for professors that assists with grading handwritten exams and multiple-choice questions. It includes confidence-weighted grading, OCR transcript inspection, rubric configuration, an interactive review queue, appeal handling, and class analytics.

The repository is structured as a monorepo containing the React frontend and a FastAPI backend service.

---

## Architecture Overview

```
GradeAssist/
├── frontend/             # React + TypeScript + Vite + Tailwind CSS frontend
├── backend/              # Python + FastAPI backend service (skeleton)
├── docs/                 # Documentation & API Contract
│   └── API_CONTRACT.md   # Complete REST API specification
└── README.md             # This file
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

## Backend Setup (Skeleton)

### Prerequisites
- Python 3.10+
- pip

### Running the Backend

1. Navigate to the backend directory:
   ```bash
   cd backend
   ```

2. Create and activate a virtual environment:
   ```bash
   # On macOS/Linux:
   python3 -m venv venv
   source venv/bin/activate

   # On Windows (PowerShell):
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```

3. Install requirements:
   ```bash
   pip install -r requirements.txt
   ```

4. Start the FastAPI server:
   ```bash
   uvicorn app.main:app --reload --port 8000
   ```

5. Verify:
   - Health check: [http://localhost:8000/health](http://localhost:8000/health)
   - Interactive Swagger API docs: [http://localhost:8000/docs](http://localhost:8000/docs)

---

## API Contract

Refer to [docs/API_CONTRACT.md](docs/API_CONTRACT.md) for the complete list of endpoints, request bodies, query parameters, and response schemas.
