from datetime import datetime

import pytest

from fightdb.decisions import prompt
from fightdb.features.stat_meta import STATS


def _side(name: str, **stats: object) -> dict[str, object]:
    row: dict[str, object] = {
        "bout_id": "b1",
        "fighter_name": name,
        "event_date": datetime(2026, 12, 12),
        "weight_class": "Lightweight Bout",
        "sex": "M",
        "is_title": False,
        "scheduled_rounds": 3,
        "self_stance": "Orthodox",
    }
    for s in STATS:
        row[f"self_{s.key}"] = stats.get(s.key, 1.23456)
    return row


def test_stat_keys_leave_out_fight_wear():
    keys = prompt.stat_keys()
    assert "last_ko_loss" not in keys and "last_five_round_war" not in keys
    wear = {s.key for s in STATS if s.group == "Fight wear"}
    assert wear and not wear & set(keys)
    assert "reach_cm" in keys
    assert prompt.stat_keys({"self_reach_cm"}) == ["reach_cm"]


def test_variants_show_only_what_they_should():
    a, b = _side("Alpha One", reach_cm=float("nan")), _side("Beta Two")
    keys = prompt.stat_keys()
    anon = prompt.build_state(a, b, keys, "anon")
    text = str(anon)
    assert "Alpha" not in text and "2026" not in text
    assert anon["stats"]["Reach (cm)"] == {"A": None, "B": 1.235}
    assert "Career knockdowns absorbed" not in anon["stats"]

    named = prompt.build_state(a, b, keys, "named")
    assert named["bout"]["fighter_a"] == "Alpha One" and named["bout"]["date"] == "2026-12-12"
    assert named["stats"] == anon["stats"]

    names_only = prompt.build_state(a, b, keys, "names_only")
    assert "stats" not in names_only and names_only["bout"]["fighter_b"] == "Beta Two"
    with pytest.raises(ValueError):
        prompt.build_state(a, b, keys, "nope")


def test_questions_follow_scheduled_rounds():
    q = prompt.build_questions(5)
    assert list(q["round"]["criteria"]) == ["r1", "r2", "r3", "r4", "r5", "decision"]
    assert list(q["method"]["criteria"]) == prompt.METHOD_OPTIONS


def test_side_flip_is_deterministic_and_balanced():
    flips = [prompt.shown_as_a(f"bout{i}", True) for i in range(1000)]
    assert flips == [prompt.shown_as_a(f"bout{i}", True) for i in range(1000)]
    assert 400 < sum(flips) < 600
    assert all(prompt.shown_as_a(f"bout{i}", False) != f for i, f in enumerate(flips))


def test_choice_probs_normalises_and_treats_refusal_as_unanswered():
    assert prompt.choice_probs(
        {"type": "choice", "probabilities": {"A": 3, "B": 1}}, ["A", "B"]
    ) == {
        "A": 0.75,
        "B": 0.25,
    }
    assert prompt.choice_probs({"type": "choice", "choice": "B"}, ["A", "B"]) == {"A": 0, "B": 1}
    assert prompt.choice_probs({"type": "refusal"}, ["A", "B"]) is None
    assert prompt.choice_probs(None, ["A", "B"]) is None


def test_correction_softens_overconfident_answers():
    p = prompt.corrected("openai/gpt-6-luna-decisions", "winner", {"A": 1.0, "B": 0.0})
    assert 0.5 < p["A"] < 0.75
    assert prompt.corrected("unknown/model", "winner", {"A": 0.9, "B": 0.1})["A"] == 0.9
