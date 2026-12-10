"""Turn one bout into a decisions request: a `state` and three choice questions.

Ported from the fight-decisions-lab backtest (github.com/kevinofsydney/fight-decisions-lab), so
answers stored here are comparable with that study. Variants:

- anon: pre-fight stats only, fighters labelled A and B, no names or dates.
- named: the same stats plus names and the event date.
- names_only: names, date and division, no stats.

On bouts that have already happened, `named` and `names_only` measure what the model remembers
about the fight, not prediction. Only bouts predicted before the event test them fairly.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping
from typing import Any

from fightdb.features.stat_meta import STATS

PROMPT_VERSION = "v1"
VARIANTS = ("anon", "named", "names_only")
VARIANT_LABELS = {
    "anon": "Stats only",
    "named": "Stats + names",
    "names_only": "Names only",
}

# USD per 1M input tokens, checked 2026-12-10. Output tokens are free on all three.
MODELS = {
    "typesafe/jev-1.14": "Jev 1.14",
    "google/gemini-decision-1": "Gemini Decision 1",
    "openai/gpt-6-luna-decisions": "GPT-6 Luna",
}
PRICES = {
    "typesafe/jev-1.14": 0.042,
    "google/gemini-decision-1": 0.10,
    "openai/gpt-6-luna-decisions": 0.10,
}

# One temperature per model and question, fitted on 200 2008-2011 bouts (stats only) in the lab
# (results/summary.json). All three are overconfident; GPT-6 Luna says 0% or 100% in 43% of bouts.
TEMPERATURES: dict[str, dict[str, float]] = {
    "typesafe/jev-1.14": {"winner": 0.28, "method": 0.36, "round": 0.5},
    "google/gemini-decision-1": {"winner": 0.76, "method": 0.74, "round": 0.78},
    "openai/gpt-6-luna-decisions": {"winner": 0.04, "method": 0.1, "round": 0.12},
}

# The owner excluded fight-wear and related features from prediction work (AGENTS.md).
EXCLUDED_GROUPS = frozenset({"Fight wear"})
EXCLUDED_KEYS = frozenset({"last_ko_loss", "last_five_round_war"})

# Same seed as the lab, so a bout shows the same fighter as A here and there.
SIDE_SEED = "fight-decisions-lab-v1"

TASK = (
    "You are predicting the result of a professional UFC bout from pre-fight information only. "
    "Every statistic was computed from fights before this one. Draws and no contests are "
    "excluded, so exactly one fighter wins. A null value means the statistic is unknown."
)

METHODS = {"ko_tko": "KO or TKO", "sub": "submission", "dec": "decision"}
METHOD_OPTIONS = [f"{side}_{m}" for side in ("a", "b") for m in METHODS]
EPS = 1e-6


def round_options(scheduled_rounds: int) -> list[str]:
    return [f"r{i}" for i in range(1, scheduled_rounds + 1)] + ["decision"]


def stat_keys(available: set[str] | None = None) -> list[str]:
    """Stats the models see: every comparable stat except the excluded fight-wear ones.

    `available` limits them to `bout_sides` columns that exist (as `self_<key>`)."""
    return [
        s.key
        for s in STATS
        if s.group not in EXCLUDED_GROUPS
        and s.key not in EXCLUDED_KEYS
        and (available is None or f"self_{s.key}" in available)
    ]


def _label(key: str) -> str:
    s = next(s for s in STATS if s.key == key)
    if s.unit and s.unit != "%" and s.unit.lower() not in s.label.lower():
        return f"{s.label} ({s.unit})"
    return s.label


def shown_as_a(bout_id: str, is_a: bool) -> bool:
    """Deterministic coin flip per bout: is this side shown to the model as fighter A?

    Source order is far from random: the listed-first fighter wins 77% of pre-2012 bouts.
    """
    flip = hashlib.sha256(f"{SIDE_SEED}:{bout_id}".encode()).digest()[0] % 2 == 1
    return is_a != flip


def _clean(v: Any) -> Any:
    """JSON-safe scalar: NaN and NA become None, floats are rounded."""
    if hasattr(v, "item"):
        v = v.item()
    if v is None:
        return None
    if isinstance(v, float):
        return None if math.isnan(v) else round(v, 3)
    try:
        if v != v:  # pandas NA / NaT
            return None
    except TypeError:
        return None
    return v


def build_state(
    a: Mapping[str, Any], b: Mapping[str, Any], keys: list[str], variant: str
) -> dict[str, Any]:
    """`a` and `b` are the two `bout_sides` rows, already in shown order."""
    if variant not in VARIANTS:
        raise ValueError(variant)
    bout: dict[str, Any] = {
        "division": _clean(a["weight_class"]),
        "sex": _clean(a["sex"]),
        "title_fight": bool(_clean(a["is_title"])),
        "scheduled_rounds": int(a["scheduled_rounds"]),
    }
    if variant != "anon":
        bout["date"] = str(_clean(a["event_date"]))[:10]
        bout["fighter_a"] = a["fighter_name"]
        bout["fighter_b"] = b["fighter_name"]
    state: dict[str, Any] = {"task": TASK, "bout": bout}
    if variant == "names_only":
        return state
    # One entry per stat holding both fighters, so each label is sent once.
    stats: dict[str, dict[str, Any]] = {
        "Stance": {"A": _clean(a.get("self_stance")), "B": _clean(b.get("self_stance"))}
    }
    for key in keys:
        stats[_label(key)] = {"A": _clean(a[f"self_{key}"]), "B": _clean(b[f"self_{key}"])}
    state["stats"] = stats
    return state


def build_questions(scheduled_rounds: int) -> dict[str, dict[str, Any]]:
    method = {
        f"{side}_{m}": f"Fighter {side.upper()} wins by {label}"
        for side in ("a", "b")
        for m, label in METHODS.items()
    }
    rounds = {f"r{i}": f"The fight is stopped in round {i}" for i in range(1, scheduled_rounds + 1)}
    rounds["decision"] = f"The fight goes all {scheduled_rounds} rounds to the judges"
    return {
        "winner": {
            "type": "choice",
            "instructions": "Which fighter wins this bout?",
            "criteria": {"A": "Fighter A wins", "B": "Fighter B wins"},
        },
        "method": {
            "type": "choice",
            "instructions": "Who wins, and by what method?",
            "criteria": method,
        },
        "round": {
            "type": "choice",
            "instructions": "When does the fight end?",
            "criteria": rounds,
        },
    }


def choice_probs(answer: Any, options: list[str]) -> dict[str, float] | None:
    """Probabilities for a choice answer, or None if it was refused or malformed."""
    if not isinstance(answer, dict) or answer.get("type") != "choice":
        return None
    probs = answer.get("probabilities")
    if not probs:
        pick = answer.get("choice")
        if pick not in options:
            return None
        return {o: float(o == pick) for o in options}
    total = sum(float(probs.get(o) or 0.0) for o in options)
    if total <= 0:
        return None
    return {o: float(probs.get(o) or 0.0) / total for o in options}


def temper(probs: Mapping[str, float], t: float) -> dict[str, float]:
    """Raise each probability to the power t and renormalise; t < 1 softens."""
    w = {k: max(v, EPS) ** t for k, v in probs.items()}
    total = sum(w.values())
    return {k: v / total for k, v in w.items()}


def corrected(model: str, question: str, probs: Mapping[str, float]) -> dict[str, float]:
    """Probabilities corrected for the model's overconfidence (unchanged for unknown models)."""
    t = TEMPERATURES.get(model, {}).get(question)
    return dict(probs) if t is None else temper(probs, t)
