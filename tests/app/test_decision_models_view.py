import json
from datetime import date, datetime

import pandas as pd

from fightdb.app import decision_models_view as view


def _pred(bout_id="espn:1", model="typesafe/jev-1.14", variant="anon", p_a=0.9, **kw):
    row = {
        "bout_id": bout_id,
        "model": model,
        "variant": variant,
        "event_date": date(2026, 12, 12),
        "fighter_a_id": "f2",
        "fighter_b_id": "f1",
        "fighter_a_name": "Bruno Beta",
        "fighter_b_name": "Adam Alpha",
        "p_a": p_a,
        "method_probs": json.dumps(
            {
                "a_ko_tko": 0.5,
                "a_sub": 0.1,
                "a_dec": 0.2,
                "b_ko_tko": 0.1,
                "b_sub": 0.05,
                "b_dec": 0.05,
            }
        ),
        "round_probs": json.dumps({"r1": 0.5, "r2": 0.2, "r3": 0.1, "decision": 0.2}),
        "predicted_at": datetime(2026, 12, 10, 11, 0),
    }
    return row | kw


def test_for_bout_matches_by_id_fighters_or_names():
    preds = pd.DataFrame(
        [
            _pred(),
            _pred(bout_id="other", fighter_a_id="x", fighter_b_id="y"),
            _pred(bout_id="renamed", fighter_a_id="tba:1", fighter_a_name="Bruno Beta"),
            _pred(
                bout_id="nope",
                fighter_a_id="z",
                fighter_b_id="w",
                fighter_a_name="Carl C",
                fighter_b_name="Dan D",
            ),
        ]
    )
    rows = view.for_bout(preds, "abc123", ("f1", "f2"), ("Adam Alpha", "Bruno Beta"))
    assert list(rows["bout_id"]) == ["espn:1"]  # one row per model and variant
    own = view.for_bout(
        pd.concat([preds, pd.DataFrame([_pred(bout_id="abc123")])]),
        "abc123",
        ("f1", "f2"),
        ("Adam Alpha", "Bruno Beta"),
    )
    assert list(own["bout_id"]) == ["abc123"]


def test_bout_table_shows_corrected_picks_per_variant():
    rows = pd.DataFrame(
        [
            _pred(),
            _pred(variant="named", p_a=0.2),
            _pred(model="openai/gpt-6-luna-decisions", p_a=None),
        ]
    )
    table = view.bout_table(rows)
    assert list(table["Model"]) == ["Jev 1.14", "GPT-6 Luna"]
    jev = table.iloc[0]
    # Jev's 90% is corrected towards 50% (temperature 0.28).
    assert jev["Stats only"].startswith("Bruno Beta ") and jev["Stats only"] != "Bruno Beta 90%"
    assert jev["Stats + names"].startswith("Adam Alpha ")
    assert jev["Names only"] == "–"
    assert jev["Most likely ending (stats only)"].startswith("Bruno Beta by KO/TKO")
    assert "ends in R1" in jev["Most likely ending (stats only)"]
    assert table.iloc[1]["Stats only"] == "no answer"


def test_asked_after_flags_answers_given_on_or_after_fight_day():
    rows = pd.DataFrame([_pred()])
    assert not view.asked_after(rows, date(2026, 12, 12))
    rows = pd.DataFrame([_pred(predicted_at=datetime(2026, 12, 13, 1, 0))])
    assert view.asked_after(rows, date(2026, 12, 12))
