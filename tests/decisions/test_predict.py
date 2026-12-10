import json
from datetime import date, datetime, timedelta

import duckdb
import pytest

from fightdb.decisions import evaluate, predict, prompt
from fightdb.sources.http import DecisionsError
from tests.conftest import FIXTURES

ANSWER = json.loads((FIXTURES / "openrouter" / "decision.json").read_text(encoding="utf-8"))
REFUSAL = json.loads((FIXTURES / "openrouter" / "refusal.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 10, 12, 0)


class FakeModels:
    def __init__(self, reply=ANSWER):
        self.bodies: list[dict] = []
        self.reply = reply

    def __call__(self, body: dict) -> dict:
        self.bodies.append(body)
        return self.reply(body) if callable(self.reply) else self.reply


def _rows(con: duckdb.DuckDBPyConnection) -> list[tuple]:
    return con.execute(
        "SELECT bout_id, model, variant, p_a, cost, origin, served_model FROM decision_predictions"
    ).fetchall()


def test_completed_pairs_follow_the_side_flip(synthetic_db):
    pairs = predict.load_pairs(synthetic_db, "completed")
    assert pairs
    for a, b in pairs:
        assert a["bout_id"] == b["bout_id"] and a["fighter_id"] != b["fighter_id"]
        assert prompt.shown_as_a(a["bout_id"], bool(a["is_a"]))
        assert a["method_group"] in ("ko_tko", "sub", "dec")
    flipped = sum(not a["is_a"] for a, _ in pairs)
    assert 0 < flipped < len(pairs)


def test_run_stores_answers_and_skips_done_ones(synthetic_db):
    pairs = predict.load_pairs(synthetic_db, "completed")[:2]
    fake = FakeModels()
    jobs = predict.plan(synthetic_db, pairs)
    assert len(jobs) == 2 * 3 * 3
    res = predict.run(synthetic_db, jobs, fake, budget=1.0, origin="backfill", now=lambda: NOW)
    assert res.stored == 18 and res.refused == 0 and not res.errors
    assert res.spent == pytest.approx(18 * 8.883e-05)
    rows = _rows(synthetic_db)
    assert {r[2] for r in rows} == set(prompt.VARIANTS)
    assert all(r[3] == pytest.approx(0.62) and r[5] == "backfill" for r in rows)
    assert rows[0][6] == "typesafe/jev-1.14-20261014"
    anon = next(
        b for b in fake.bodies if "stats" in b["state"] and "date" not in b["state"]["bout"]
    )
    assert set(anon) == {"model", "state", "questions"}
    wear = {"Career knockdowns absorbed", "Previous fight was KO/TKO loss"}
    assert not wear & set(anon["state"]["stats"])
    assert predict.plan(synthetic_db, pairs) == []


def test_budget_stops_before_overspending(synthetic_db):
    pairs = predict.load_pairs(synthetic_db, "completed")
    jobs = predict.plan(synthetic_db, pairs, models=["typesafe/jev-1.14"], variants=["anon"])
    assert len(jobs) > 8
    # Dearer than the size-based estimate: after the first batch the check uses the real cost.
    pricey = dict(ANSWER, usage={"cost": 0.0001})
    res = predict.run(synthetic_db, jobs, FakeModels(pricey), budget=0.0011, origin="backfill")
    assert res.stored == 8 and res.spent == pytest.approx(0.0008)
    assert res.skipped_for_budget == len(jobs) - 8


def test_refusals_are_stored_and_errors_are_not(synthetic_db):
    pairs = predict.load_pairs(synthetic_db, "completed")[:1]
    jobs = predict.plan(synthetic_db, pairs, variants=["anon"])

    def reply(body: dict) -> dict:
        if body["model"] == "google/gemini-decision-1":
            raise DecisionsError(400, "bad request")
        return REFUSAL if body["model"].startswith("openai") else ANSWER

    res = predict.run(synthetic_db, jobs, FakeModels(reply), budget=1.0, origin="backfill")
    assert res.stored == 2 and res.refused == 1 and len(res.errors) == 1
    by_model = {r[1]: r[3] for r in _rows(synthetic_db)}
    assert by_model == {
        "typesafe/jev-1.14": pytest.approx(0.62),
        "openai/gpt-6-luna-decisions": None,
    }


def test_import_lab_runs(synthetic_db, tmp_path):
    a, _ = predict.load_pairs(synthetic_db, "completed")[0]
    rec = {
        "bout_id": a["bout_id"],
        "model": "typesafe/jev-1.14",
        "variant": "named",
        "served_model": "typesafe/jev-1.14-20261014",
        "answers": ANSWER["answers"],
        "usage": ANSWER["usage"],
        "ts": "2026-12-10T06:50:12+00:00",
    }
    path = tmp_path / "run.jsonl"
    lines = [rec, dict(rec, bout_id="missing"), {"bout_id": a["bout_id"], "error": "HTTP 500"}]
    path.write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
    assert predict.import_lab_runs(synthetic_db, [path]) == {
        "records": 2,
        "imported": 1,
        "not_found": 1,
    }
    assert predict.import_lab_runs(synthetic_db, [path])["imported"] == 0
    row = synthetic_db.execute(
        "SELECT fighter_a_id, origin, predicted_at FROM decision_predictions"
    ).fetchone()
    assert row == (a["fighter_id"], "import", datetime(2026, 12, 10, 6, 50, 12))


def test_scored_and_summary(synthetic_db):
    pairs = predict.load_pairs(synthetic_db, "completed")
    jobs = predict.plan(synthetic_db, pairs, variants=["anon", "named"])
    predict.run(synthetic_db, jobs, FakeModels(), budget=10.0, origin="backfill", now=lambda: NOW)
    df = evaluate.scored(synthetic_db)
    assert len(df) == len(jobs)
    assert df["y"].notna().all() and not df["before_fight"].any()
    # A is always given 62%, so accuracy is the share of bouts A won.
    a_won = df.drop_duplicates("bout_id")["y"].mean()
    # The synthetic database has no closing odds or walk-forward model, so give it some.
    df["closing_p_a"] = 0.6
    df["fdb_p_a"] = 0.55
    df["ll_market"] = df["ll_fdb"] = 0.69
    table = evaluate.summary(df)
    assert set(table["variant"]) == {"Stats only", "Stats + names"}
    jev = table[(table["model"] == "Jev 1.14") & (table["variant"] == "Stats only")]
    assert jev["n"].sum() == len(pairs)
    assert (jev["accuracy"] * jev["n"]).sum() / len(pairs) == pytest.approx(a_won)
    assert table["timing"].str.startswith("after the fight").all()


def test_scored_links_an_espn_prediction_to_its_result(synthetic_db):
    pairs = predict.load_pairs(synthetic_db, "completed")

    def rematches(a: dict) -> int:
        """Bouts between the same two fighters within three days (none in real data)."""
        ids = {a["fighter_id"], a["opp_id"]}
        return sum(
            {x["fighter_id"], x["opp_id"]} == ids
            and abs((pd_date(x["event_date"]) - pd_date(a["event_date"])).days) <= 3
            for x, _ in pairs
        )

    a, b = next((a, b) for a, b in pairs if rematches(a) == 1)
    job = predict.Job("espn:999", "typesafe/jev-1.14", "anon", dict(a, bout_id="espn:999"), b)
    before = pd_date(a["event_date"]) - timedelta(days=2)
    predict.run(
        synthetic_db,
        [job],
        FakeModels(),
        budget=1.0,
        origin="refresh",
        now=lambda: datetime.combine(before, datetime.min.time()),
    )
    df = evaluate.scored(synthetic_db)
    assert df["r_bout_id"].iloc[0] == a["bout_id"]
    assert df["y"].iloc[0] == a["won"]
    assert bool(df["before_fight"].iloc[0])


def pd_date(v) -> date:
    import pandas as pd

    return pd.Timestamp(v).date()


def test_estimate_is_in_the_right_range(synthetic_db):
    pairs = predict.load_pairs(synthetic_db, "completed")[:1]
    job = predict.plan(synthetic_db, pairs, ["typesafe/jev-1.14"], ["anon"])[0]
    # A real stats-only request to Jev costs about $0.00009 (2,100 input tokens).
    assert 0.00003 < predict.estimate_cost(job, prompt.stat_keys()) < 0.0003
