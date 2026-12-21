# Agentic DataOps Copilot — FastAPI service + CLI, fully offline by default.
FROM python:3.11-slim

WORKDIR /app

# Install the package first (pyproject: pydantic, langgraph, duckdb, fastapi, uvicorn)
COPY pyproject.toml README.md ./
COPY app ./app
COPY evals ./evals
RUN pip install --no-cache-dir .

# Runbook data used by the RAG layer (app/rag.py resolves ../data/runbooks)
COPY data ./data
# Note: Streamlit UI (ui/) is not installed in this image; API + CLI only.

EXPOSE 8000

# Default: FastAPI service. CLI alternative:
#   docker run --rm agentic-dataops-copilot dataops-copilot demo --graph --approve
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
