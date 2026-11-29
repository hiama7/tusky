"""Storing, reusing, approving and limiting analyses, against `tusky_test`.

The model is a scripted stand-in. Only rows made here are touched.
"""

from __future__ import annotations

import pytest

from app.ai.writer import LLMFailed
from app.analysis.schemas import NewsText

from test_data import TEST_URL, TOKEN, api, conn, football  # noqa: F401 - shared fixtures

SUBJECTS = 2_000_000_100  # news ids far from anything real


@pytest.fixture(autouse=True)
def clean(conn):  # noqa: F811
    def wipe():
        conn.rollback()
        try:
            conn.execute("delete from ai_analyses where subject_id >= %s or llm_model = 'pytest'", (SUBJECTS,))
            conn.execute("delete from ai_analysis_logs where subject_id >= %s or llm_model = 'pytest'", (SUBJECTS,))
        except Exception as err:  # noqa: BLE001
            pytest.skip(f"the AI tables are missing from tusky_test ({type(err).__name__}); run `npm test` once")
        conn.commit()

    wipe()
    yield
    wipe()


class Model:
    """Counts how often it is asked."""

    def __init__(self, fail=False):
        self.calls, self.fail = 0, fail

    def __call__(self, messages, schema):
        self.calls += 1
        if self.fail:
            raise LLMFailed("the model request failed (Timeout)")
        answer = NewsText(sport="football", teams=[], players=[], tournament=None, summary="It says Alpha train.",
                          possible_implications=[], importance="low")
        return answer, 10, 5


def client(model, **env):
    c, auth = api()
    c.app.state.writer = model
    if env:
        c.app.state.settings = c.app.state.settings.model_copy(update=env)
    return c, auth


def news(c, auth, number=0, title="Alpha train", **params):
    body = {"article": {"id": SUBJECTS + number, "title": title, "published_at": "2026-02-01T00:00:00Z"}}
    return c.post("/ai/analyze/news", json=body, headers=auth, params=params)


def forget(conn, ids):  # noqa: F811 - tidy rows the model name does not mark
    conn.execute("delete from ai_analyses where subject_id = any(%s) and kind = 'match'", (ids,))
    conn.execute("delete from ai_analysis_logs where subject_id = any(%s) and kind = 'match'", (ids,))
    conn.commit()


def test_the_same_inputs_are_paid_for_once(conn):  # noqa: F811
    model = Model()
    c, auth = client(model)
    with c:
        first, again = news(c, auth).json(), news(c, auth).json()
        assert (first["cached"], again["cached"], model.calls) == (False, True, 1)
        assert again["id"] == first["id"] and again["result"]["status"] == "ok"
        assert news(c, auth, title="Alpha train again").json()["cached"] is False
        assert news(c, auth, force=True).json()["id"] != first["id"]
        assert model.calls == 3
    statuses = [r[0] for r in conn.execute("select status from ai_analysis_logs where subject_id = %s order by id", (SUBJECTS,))]
    assert statuses == ["ok", "cached", "ok", "ok"]


def test_approval_replaces_and_can_be_withdrawn():
    c, auth = client(Model())
    path = f"/ai/analyses/news/{SUBJECTS}"
    with c:
        first = news(c, auth).json()["id"]
        assert c.get(path, headers=auth).json()["approved"] is None
        assert c.post(f"/ai/analyses/{first}/approve", json={"approved_by": "admin"}, headers=auth).status_code == 200
        second = news(c, auth, force=True).json()["id"]
        pair = c.get(path, headers=auth).json()
        assert (pair["latest"]["id"], pair["approved"]["id"]) == (second, first)  # a new draft changes nothing shown
        c.post(f"/ai/analyses/{second}/approve", json={"approved_by": "admin"}, headers=auth)
        assert c.get(path, headers=auth).json()["approved"]["id"] == second
        assert c.post(path + "/withdraw", headers=auth).json() == {"withdrawn": 1}
        assert c.get(path, headers=auth).json()["approved"] is None


def test_only_a_checked_analysis_can_be_approved(conn):  # noqa: F811
    c, auth = client(lambda messages, schema: (None, 1, 1))  # never fits the structure
    with c:
        rejected = news(c, auth).json()
        assert rejected["result"]["status"] == "rejected" and rejected["result"]["analysis"] is None
        refused = c.post(f"/ai/analyses/{rejected['id']}/approve", json={"approved_by": "admin"}, headers=auth)
        assert refused.status_code == 409
        assert c.post("/ai/analyses/2000000000/approve", json={"approved_by": "a"}, headers=auth).status_code == 409


def test_failures_are_logged_and_the_daily_limit_stops_new_work():
    model = Model(fail=True)
    c, auth = client(model)
    with c:
        assert news(c, auth).status_code == 502
        usage = c.get("/ai/usage", headers=auth).json()
        assert any(e["subject_id"] == SUBJECTS for e in usage["recent_errors"]) and usage["daily_limit"] == 100
    model = Model()
    c, auth = client(model, daily_limit=0)
    with c:
        assert news(c, auth, number=1).status_code == 429 and model.calls == 0


def test_a_match_is_stored_with_the_probabilities_it_was_written_about(conn, football):  # noqa: F811
    c, auth = api()  # the fake provider: a dry run
    target = football["target"]
    forget(conn, [target])
    try:
        with c:
            stored = c.post(f"/ai/analyze/match/{target}", json={}, headers=auth).json()
            assert stored["result"]["status"] == "dry_run" and stored["result"]["model_output"]["p_home"] == 0.5
            assert c.post(f"/ai/analyze/match/{target}", json={}, headers=auth).json()["cached"] is True
            assert c.post(f"/ai/analyses/{stored['id']}/approve", json={"approved_by": "a"}, headers=auth).status_code == 409
            assert c.get(f"/ai/analyses/match/{target}", headers=auth).json()["latest"]["id"] == stored["id"]
            thin = c.post(f"/ai/analyze/team/{football['home']}", headers=auth).json()  # its matches are in the future
            assert (thin["id"], thin["result"]["status"]) == (None, "insufficient_data")
            assert c.post("/ai/analyze/match/2000000000", headers=auth).status_code == 404
        row = conn.execute("select model_version, status from ai_analyses where id = %s", (stored["id"],)).fetchone()
        assert row == ("test-2030-01-31", "dry_run")
    finally:
        forget(conn, [target])
        conn.execute("delete from ai_analysis_logs where kind = 'team' and subject_id = %s", (football["home"],))
        conn.commit()


assert TEST_URL and TOKEN  # imported for the fixtures above
