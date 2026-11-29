"""Which probabilities an analysis is about, and what the model says pushed them.

The website shows its published probabilities, which an admin may have changed, or which
may be older than the newest model run. The analysis must be about those. The model's
factors are only given when the published numbers are the stored model's own.

Nothing here calculates a probability: numbers are only compared and put into words.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from ..services.schemas import MatchEvidence

Side = Literal["home", "draw", "away"]
# the website rounds to hundredths of a percent and makes the three add to 100
SAME_WITHIN = 0.1

FACTOR_NAMES = {
    "home_advantage": "home advantage",
    "strength_ratings": "the strength ratings",
    "scoring_form": "recent scoring and conceding",
    "rest": "days of rest",
    "competition_and_experience": "the competition's scoring level and the amount of history held",
}


class Published(BaseModel):
    """As on the website, in percent. `team_a` is the home side (listed first)."""

    team_a: float = Field(ge=0, le=100)
    draw: float | None = Field(None, ge=0, le=100)
    team_b: float = Field(ge=0, le=100)
    source: Literal["model", "manual"] = "model"

    @model_validator(mode="after")
    def adds_up(self) -> "Published":
        if abs(self.team_a + (self.draw or 0) + self.team_b - 100) > 0.1:
            raise ValueError("the probabilities must add up to 100")
        return self


class Factor(BaseModel):
    factor: str
    favours: str | None  # a team name, or None when it barely matters
    strength: Literal["strong", "moderate", "slight", "negligible"]


class Shown(BaseModel):
    # model: the stored model's own numbers. published: numbers that differ from them,
    # or that no stored model run backs.
    basis: Literal["model", "published"]
    values: list[tuple[Side, float]]  # percent
    favourite: Side
    statement: str
    factors: list[Factor] = []


def _same(published: Published, evidence: MatchEvidence) -> bool:
    model = evidence.model
    if not model or published.source != "model":
        return False
    pairs = [(published.team_a, model.p_home), (published.draw or 0, model.p_draw), (published.team_b, model.p_away)]
    return all(abs(shown - p * 100) <= SAME_WITHIN for shown, p in pairs)


def _strength(effect: float) -> str:
    size = abs(effect)
    return "strong" if size >= 0.15 else "moderate" if size >= 0.05 else "slight" if size >= 0.02 else "negligible"


def _factors(evidence: MatchEvidence) -> list[Factor]:
    effects = (evidence.model.factors if evidence.model else None) or {}
    out = []
    for name, effect in sorted(effects.items(), key=lambda item: abs(item[1]), reverse=True):
        if name not in FACTOR_NAMES:
            continue
        strength = _strength(effect)
        team = evidence.match.home_team if effect > 0 else evidence.match.away_team
        out.append(Factor(factor=FACTOR_NAMES[name], favours=None if strength == "negligible" else team, strength=strength))
    return out


def shown_probabilities(evidence: MatchEvidence, published: Published | None = None) -> Shown | None:
    """None when there is nothing published and no stored prediction."""
    model = evidence.model
    if published:
        values = [("home", published.team_a), ("draw", published.draw), ("away", published.team_b)]
        basis = "model" if _same(published, evidence) else "published"
        written = [(side, v, f"{v:g}") for side, v in values if v is not None and (side != "draw" or v > 0)]
    elif model:
        basis = "model"
        values = [("home", model.p_home), ("draw", model.p_draw), ("away", model.p_away)]
        written = [(side, p * 100, f"{p * 100:.1f}") for side, p in values if side != "draw" or p > 0]
    else:
        return None
    names = {"home": f"{evidence.match.home_team} to win", "draw": "a draw", "away": f"{evidence.match.away_team} to win"}
    parts = [f"{names[side]} {text}%" for side, _, text in written]
    lead = "The model's probabilities" if basis == "model" else "Published probabilities"
    return Shown(
        basis=basis,
        values=[(side, v) for side, v, _ in written],
        favourite=max(written, key=lambda item: item[1])[0],
        statement=f"{lead}: {', '.join(parts[:-1])} and {parts[-1]}.",
        factors=_factors(evidence) if basis == "model" else [],
    )
