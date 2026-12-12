"""FastAPI backend for the GLOW web app (upload, live agent progress, results).

For now only a health check; upload and the agents come in the next milestones.
Run: docker compose up   ->   http://127.0.0.1:8000/health
"""
from fastapi import FastAPI

from glow import doctor

app = FastAPI(title="GLOW")


@app.get("/health")
def health() -> dict:
    """Same checks as `python -m glow.doctor`, as JSON."""
    return doctor.as_dict(doctor.run_checks())
