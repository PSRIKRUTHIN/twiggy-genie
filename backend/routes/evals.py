"""Evaluation results route — returns real evals/results.json without fabricating metrics."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter

router = APIRouter(prefix="/api/evals", tags=["evals"])

RESULTS_PATH = Path(__file__).resolve().parent.parent.parent / "evals" / "results.json"


@router.get("/results")
async def get_eval_results() -> Dict[str, Any]:
    if not RESULTS_PATH.exists():
        return {
            "status": "pending",
            "message": "Evaluation suite has not been executed yet.",
            "metrics": None,
            "intents": [],
        }
    with RESULTS_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)
