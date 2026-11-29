"""What the website sends and receives, held in `ai-service/contract/` and used by both
test suites: here to check the files are what this service really accepts and produces,
and in backend/PREDICTX/tests/analysis.test.js to check the website against them.

After a deliberate change: `UPDATE_CONTRACT=1 npm run ai:test`, then run the backend tests.
"""

from __future__ import annotations

import json
import os
from datetime import timedelta
from pathlib import Path

from app.analysis import service
from app.analysis.probabilities import Published
from app.analysis.schemas import Side
from app.api.analysis_routes import MatchRequest
from app.rag.documents import Article

from test_analysis import NOW, SETTINGS, Scripted, evidence, text

FOLDER = Path(__file__).resolve().parents[1] / "contract"
VOLATILE = ("generated_at", "input_hash")


def request_sample() -> dict:
    return {
        "articles": [{
            "id": 9, "title": "Alpha striker injured", "summary": "The Alpha forward hurt a knee.", "body": "The Alpha forward hurt a knee.",
            "category": "Football", "publisher": "The Paper", "url": "https://example.com/a",
            "published_at": (NOW - timedelta(days=1)).isoformat(),
        }],
        "published": {"team_a": 52.4, "draw": 27.6, "team_b": 20.0, "source": "model"},
    }


def response_sample() -> dict:
    facts = evidence()
    facts.model.factors = {"strength_ratings": 0.31, "rest": 0.001}
    written = text(
        key_players=[], home=Side(strengths=["Scored 3 last time out."], weaknesses=["Only 1 match of evidence."]),
        risk_factors=["A report says an Alpha forward is injured."],
    )
    result = service.analyse_match(
        SETTINGS, Scripted(written), facts, [Article(**request_sample()["articles"][0])], Published(**request_sample()["published"]),
    )
    assert result.status == "ok", result.problems
    data = result.model_dump(mode="json")
    for key in VOLATILE:
        data[key] = "2026-03-01T12:00:00Z" if key == "generated_at" else "sample"
    return data


def check(name: str, current: dict):
    path = FOLDER / name
    if os.getenv("UPDATE_CONTRACT"):
        FOLDER.mkdir(exist_ok=True)
        path.write_text(json.dumps(current, indent=2) + "\n", encoding="utf-8")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved == current, f"{name} is out of date: see this file's first lines"


def test_the_request_the_website_sends_is_accepted():
    check("match-request.json", request_sample())
    MatchRequest.model_validate(json.loads((FOLDER / "match-request.json").read_text(encoding="utf-8")))


def test_the_result_the_website_reads_is_what_is_produced():
    check("match-response.json", response_sample())
