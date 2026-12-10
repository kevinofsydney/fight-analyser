"""Decision models on the Bout page ("What the decision models say") and Model Performance.

Each model was asked who wins, how and when, in three ways (stats only, stats + names, names
only). Probabilities are corrected for the models' overconfidence before they are shown.
"""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from typing import Any

import duckdb
import pandas as pd
import streamlit as st

from fightdb.app import data
from fightdb.decisions import evaluate, prompt
from fightdb.picks import MATCH_DAYS
from fightdb.sources.identity import same_matchup

log = logging.getLogger(__name__)

_ENDINGS = {"ko_tko": "KO/TKO", "sub": "submission", "dec": "decision"}

_BOUT_SQL = """
SELECT bout_id, model, variant, event_date, fighter_a_id, fighter_b_id, fighter_a_name,
       fighter_b_name, p_a, method_probs, round_probs, predicted_at
FROM decision_predictions
WHERE bout_id = ? OR event_date BETWEEN ? AND ?
"""


def has_table() -> bool:
    try:
        found = data.query(
            "SELECT count(*) AS n FROM information_schema.tables "
            "WHERE table_name = 'decision_predictions'"
        )
    except duckdb.Error:
        return False
    return bool(found["n"].iloc[0])


def for_bout(
    preds: pd.DataFrame, bout_id: str, ids: tuple[str, str], names: tuple[str, str]
) -> pd.DataFrame:
    """The stored answers about this bout. One asked while it was scheduled has the ESPN bout ID,
    so also match on the two fighters (IDs, else names) near the date."""
    if preds.empty:
        return preds

    def same(r: Any) -> bool:
        if r.bout_id == bout_id:
            return True
        if {r.fighter_a_id, r.fighter_b_id} == set(ids):
            return True
        return same_matchup(
            str(r.fighter_a_name or ""), str(r.fighter_b_name or ""), names[0], names[1]
        )

    mask = [same(r) for r in preds.itertuples()]
    out = preds[mask]
    # One answer per model and variant, preferring the one stored under this bout's own ID.
    own = out["bout_id"] == bout_id
    return pd.concat([out[own], out[~own]]).drop_duplicates(["model", "variant"])


def pick_cell(row: Any) -> str:
    """'Name 64%' for the corrected favourite, or a dash when the model refused."""
    if pd.isna(row.p_a):
        return "no answer"
    p = prompt.corrected(row.model, "winner", {"A": row.p_a, "B": 1 - row.p_a})["A"]
    name, q = (row.fighter_a_name, p) if p >= 0.5 else (row.fighter_b_name, 1 - p)
    return f"{name} {q:.0%}"


def ending_cell(row: Any) -> str:
    """The corrected most likely of the six endings, and when the fight most likely ends."""
    if not isinstance(row.method_probs, str) or not isinstance(row.round_probs, str):
        return "–"
    method = prompt.corrected(row.model, "method", json.loads(row.method_probs))
    rounds = prompt.corrected(row.model, "round", json.loads(row.round_probs))
    m = max(method, key=lambda k: method[k])
    side, how = m.split("_", 1)
    who = row.fighter_a_name if side == "a" else row.fighter_b_name
    r = max(rounds, key=lambda k: rounds[k])
    when = "goes the distance" if r == "decision" else f"ends in R{r[1:]}"
    return f"{who} by {_ENDINGS[how]} ({method[m]:.0%}); {when} ({rounds[r]:.0%})"


def bout_table(rows: pd.DataFrame) -> pd.DataFrame:
    """One row per model, one column per variant, plus the stats-only ending."""
    table = []
    for model, label in prompt.MODELS.items():
        mine = rows[rows["model"] == model]
        if mine.empty:
            continue
        line = {"Model": label}
        for variant, vlabel in prompt.VARIANT_LABELS.items():
            hit = mine[mine["variant"] == variant]
            line[vlabel] = pick_cell(next(hit.itertuples())) if not hit.empty else "–"
        anon = mine[mine["variant"] == "anon"]
        line["Most likely ending (stats only)"] = (
            ending_cell(next(anon.itertuples())) if not anon.empty else "–"
        )
        table.append(line)
    return pd.DataFrame(table)


def asked_after(rows: pd.DataFrame, event_date: date) -> bool:
    asked = pd.to_datetime(rows["predicted_at"]).dt.date
    return bool((asked >= event_date).any())


def render_bout(
    bout_id: str, ids: tuple[str, str], names: tuple[str, str], event_date: date
) -> None:
    """Draw the section, or nothing when no model has been asked about this bout."""
    if not has_table():
        return
    try:
        near = data.query(
            _BOUT_SQL,
            [
                bout_id,
                event_date - timedelta(days=MATCH_DAYS),
                event_date + timedelta(days=MATCH_DAYS),
            ],
        )
    except duckdb.Error:
        log.warning("decision predictions could not be read", exc_info=True)
        return
    rows = for_bout(near, bout_id, ids, names)
    if rows.empty:
        return
    st.subheader("What the decision models say")
    st.dataframe(bout_table(rows), hide_index=True, width="stretch")
    st.caption(
        "Three decision models on OpenRouter, each asked three ways: pre-fight stats only (the "
        "fighters labelled A and B), the same stats with names and date, and names only. "
        "Percentages are corrected for the models' overconfidence. On 2018-2026 bouts, stats "
        "only, they picked 60-61% of winners, below this site's model (62%) and the closing line "
        "(67%), and added nothing to the closing line."
    )
    if asked_after(rows, event_date):
        st.warning(
            "These answers were given after the fight. With names shown, a model can remember "
            "who won, so the two named columns measure memory, not prediction."
        )


@st.cache_data(ttl=data.TTL, show_spinner=False)
def _summary(mtime: float) -> pd.DataFrame:
    con = data.connect()
    try:
        return evaluate.summary(evaluate.scored(con))
    finally:
        con.close()


def render_eval() -> None:
    """Model Performance: the decision models against the closing line and our model."""
    if not has_table():
        return
    try:
        table = _summary(data.db_mtime())
    except duckdb.Error:
        log.warning("decision model evaluation failed", exc_info=True)
        return
    if table.empty:
        return
    st.subheader("Decision models")
    show = pd.DataFrame(
        {
            "Model": table["model"],
            "Shown": table["variant"],
            "Asked": table["timing"],
            "Bouts": table["n"],
            "Winners picked": table["accuracy"],
            "Closing line picked": table["market_accuracy"],
            "Our model picked": table["fdb_accuracy"],
            "Log loss": table["log_loss"],
            "Closing line log loss": table["market_log_loss"],
            "Our model log loss": table["fdb_log_loss"],
            "AUC": table["auc"],
            "Closing line AUC": table["market_auc"],
        }
    )
    pct = ["Winners picked", "Closing line picked", "Our model picked"]
    st.dataframe(
        show.style.format({c: "{:.1%}" for c in pct}, na_rep="–").format(
            {
                c: "{:.3f}"
                for c in [
                    "Log loss",
                    "Closing line log loss",
                    "Our model log loss",
                    "AUC",
                    "Closing line AUC",
                ]
            },
            na_rep="–",
        ),
        hide_index=True,
        width="stretch",
    )
    st.caption(
        "Each row compares the decision model with the bookmakers' closing line and this site's "
        "win model on the same finished bouts. Lower log loss is better. "
        + evaluate.MEMORY_NOTE
        + " Our model's backtest starts in 2012, so earlier bouts are compared with the closing "
        "line only."
    )
