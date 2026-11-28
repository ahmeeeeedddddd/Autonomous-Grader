# GradeAssist Backend Skeleton

Minimal placeholder FastAPI service for GradeAssist.

## Requirements
- Python 3.10+

## Getting Started

1. Create and activate a Python virtual environment:
   ```bash
   python -m venv venv
   # On Windows:
   .\venv\Scripts\activate
   # On macOS/Linux:
   source venv/bin/activate
   ```

2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

3. Run the development server:
   ```bash
   uvicorn app.main:app --reload --port 8000
   ```

4. Verify health endpoint:
   - Visit: `http://localhost:8000/health`
   - Interactive Swagger docs: `http://localhost:8000/docs`
