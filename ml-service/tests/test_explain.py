"""The factors must add up to what the model actually computed, and change nothing."""

from __future__ import annotations

import numpy as np

from tusky_ml import pipeline, synthetic
from tusky_ml.explain import GROUPS, football_factors
from tusky_ml.features import CONFIGS, build_features, trainable
from tusky_ml.models import make_predictor


def _rows():
    matches, _ = synthetic.league(sport="football", seasons=3, upcoming_rounds=1, seed=7)
    wide = build_features(matches, CONFIGS["football"])
    return matches, trainable(wide, CONFIGS["football"])


def test_factors_add_up_to_the_ratio_of_expected_goals():
    _, rows = _rows()
    predictor = make_predictor("football", "glm").fit(rows)
    sample = rows.tail(25)
    before = predictor.predict(sample)
    factors = football_factors(predictor, sample)
    lam_h, lam_a = predictor.rates(sample)
    totals = [sum(f.values()) for f in factors]
    assert set(factors[0]) == set(GROUPS)
    assert np.allclose(totals, np.log(lam_h / lam_a), atol=1e-3)
    after = predictor.predict(sample)
    assert np.array_equal(before[["p_home", "p_draw", "p_away"]], after[["p_home", "p_draw", "p_away"]])


def test_models_without_an_exact_split_get_none():
    _, rows = _rows()
    for kind in ("hgb", "ensemble"):
        assert football_factors(make_predictor("football", kind).fit(rows), rows.tail(3)) is None


def test_predictions_carry_the_factors():
    matches, _ = _rows()
    for kind, expected in (("glm", True), ("hgb", False)):
        model = pipeline.train("football", matches, kind=kind, min_matches=200)
        pred = pipeline.predict(model, matches, match_ids=matches["match_id"].tail(3).tolist())
        assert all(("factors" in d) is expected and "btts" in d for d in pred["details"])
