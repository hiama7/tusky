"""What in the inputs pushed the football GLM towards one side.

The GLM is one Poisson regression used from each side's point of view, with a log link:
log(expected goals) = intercept + sum(coefficient * standardised input). So

    log(home expected goals / away expected goals)

splits exactly into one term per input. A positive group favours the home side. These
describe the model's expected goals; the probabilities are read from those afterwards.
They are not causes of anything in the real match. Other model kinds have no such exact
split, and get none.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import PoissonRegressor

from .features import TEAM_FEATURES, team_rows

GROUPS = {
    "home_advantage": ("is_home",),
    "strength_ratings": ("rate", "elo_diff"),
    "scoring_form": ("att", "opp_def", "vatt", "opp_vdef"),
    "rest": ("rest", "opp_rest"),
    "competition_and_experience": ("comp_avg", "n", "opp_n"),
}
assert sorted(f for group in GROUPS.values() for f in group) == sorted(TEAM_FEATURES)


def football_factors(predictor, wide: pd.DataFrame) -> list[dict[str, float]] | None:
    """One {group: effect} per row of `wide`, or None when this model cannot be split."""
    regressor = getattr(predictor, "regressor", None)
    if getattr(predictor, "kind", None) != "glm" or regressor is None:
        return None
    steps = regressor.est.steps
    scaler, glm = steps[0][1], steps[-1][1]
    if not isinstance(glm, PoissonRegressor):
        return None
    home, away = team_rows(wide)
    per_input = (scaler.transform(regressor._x(home)) - scaler.transform(regressor._x(away))) * glm.coef_
    columns = {name: [TEAM_FEATURES.index(f) for f in features] for name, features in GROUPS.items()}
    totals = {name: np.sum(per_input[:, index], axis=1) for name, index in columns.items()}
    return [{name: round(float(values[i]), 4) for name, values in totals.items()} for i in range(len(wide))]
