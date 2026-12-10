"""Score stored decision-model answers against results, the closing line and our win model.

Every row of the summary compares the decision model, the bookmakers' closing line and
fight-analyser's win model on the same bouts: decided bouts where all three have a number.
Answers given after the fight (the historical backfill) are reported apart from answers given
before it; with names shown, the after-the-fight ones measure memory, not prediction.
"""

from __future__ import annotations

import json
import math
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from fightdb import picks
from fightdb.db.conn import table_exists
from fightdb.decisions import prompt

P_CLIP = 1e-4
FDB_FROM_YEAR = 2012
BEFORE = "before the fight"
AFTER = "after the fight, 2012+"
AFTER_EARLY = "after the fight, 2008-2011"

_PRED_SQL = """
SELECT bout_id, model, variant, event_date, fighter_a_id, fighter_b_id, fighter_a_name,
       fighter_b_name, scheduled_rounds, p_a, method_probs, round_probs, market_p_a, model_p_a,
       cost, predicted_at
FROM decision_predictions
"""

_COMPLETED_COLS = [
    "bout_id",
    "event_date",
    "fighter_id",
    "fighter_name",
    "opp_id",
    "opp_name",
    "won",
    "lost",
    "draw",
    "no_contest",
    "method",
    "method_group",
    "end_round",
    "self_implied_prob",
    "self_p_win",
]


def _completed(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Finished bouts, both sides. A database built without the outcome models has no
    `self_p_win`; it comes back empty rather than failing."""
    have = {r[0] for r in con.execute("DESCRIBE bout_sides").fetchall()}
    cols = ", ".join(c if c in have else f"NULL AS {c}" for c in _COMPLETED_COLS)
    return con.execute(f"SELECT {cols} FROM bout_sides WHERE status = 'completed'").df()


def _ll(p_true: np.ndarray) -> np.ndarray:
    return np.asarray(-np.log(np.clip(p_true, P_CLIP, 1.0)))


def auc(score: np.ndarray, y: np.ndarray) -> float:
    pos, neg = score[y == 1], score[y == 0]
    if len(pos) == 0 or len(neg) == 0:
        return math.nan
    gt = (pos[:, None] > neg[None, :]).mean()
    eq = (pos[:, None] == neg[None, :]).mean()
    return float(gt + 0.5 * eq)


def _result_rows(con: duckdb.DuckDBPyConnection, preds: pd.DataFrame) -> pd.DataFrame:
    """For each prediction, fighter A's row of the finished bout (empty columns if pending)."""
    sides = _completed(con)
    sides["event_date"] = pd.to_datetime(sides["event_date"])
    preds = preds.reset_index(drop=True)
    direct = preds.merge(
        sides.add_prefix("r_"),
        left_on=["bout_id", "fighter_a_id"],
        right_on=["r_bout_id", "r_fighter_id"],
        how="left",
    )
    # Bouts asked while still scheduled have an ESPN ID; their result arrives under another ID,
    # so match on the fighters and a nearby date, as My picks does.
    todo = direct["r_bout_id"].isna()
    if todo.any():
        one_side = sides.drop_duplicates("bout_id")
        p = preds[todo.to_numpy()]
        as_picks = pd.DataFrame(
            {
                "bout_id": p["bout_id"],
                "event_name": None,
                "event_date": pd.to_datetime(p["event_date"]),
                "fighter_a_id": p["fighter_a_id"],
                "fighter_a_name": p["fighter_a_name"].fillna(""),
                "fighter_b_id": p["fighter_b_id"],
                "fighter_b_name": p["fighter_b_name"].fillna(""),
                "pick_id": p["fighter_a_id"],
                "p_pick": p["p_a"],
                "model_p_pick": None,
                "market_p_pick": None,
                "saved_at": p["predicted_at"],
            },
            index=p.index,
        )
        linked = picks.score(as_picks, one_side)
        for i, row in linked.iterrows():
            if not isinstance(row["result_bout_id"], str) or pd.isna(row["y"]):
                continue
            # A's side of the result is the one that won iff A won.
            both = sides[sides["bout_id"] == row["result_bout_id"]]
            mine = both[both["won"] == int(row["y"])]
            if len(mine) != 1:
                continue
            for col, val in mine.iloc[0].items():
                direct.at[i, f"r_{col}"] = val
    return direct


def scored(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """One row per stored answer with its result attached, where the bout has finished.

    Adds `y` (1 if A won, 0 if B won), `p_a_cal` (corrected for overconfidence), `closing_p_a`,
    `fdb_p_a`, `before_fight`, and per-answer log losses for winner, method and round.
    """
    if not table_exists(con, "decision_predictions") or not table_exists(con, "bout_sides"):
        return pd.DataFrame()
    preds = con.execute(_PRED_SQL).df()
    if preds.empty:
        return preds
    df = _result_rows(con, preds)
    decisive = (df["r_won"].fillna(0) + df["r_lost"].fillna(0)) == 1
    df["y"] = np.where(decisive, df["r_won"], np.nan)
    df["p_a_cal"] = [
        np.nan if pd.isna(p) else prompt.corrected(m, "winner", {"A": p, "B": 1 - p})["A"]
        for m, p in zip(df["model"], df["p_a"], strict=True)
    ]
    df["closing_p_a"] = df["r_self_implied_prob"].astype(float)
    df["fdb_p_a"] = df["r_self_p_win"].astype(float)
    df["before_fight"] = pd.to_datetime(df["predicted_at"]).dt.normalize() < pd.to_datetime(
        df["event_date"]
    )
    y = df["y"].to_numpy(dtype=float)
    for col, src in (("ll", "p_a_cal"), ("ll_raw", "p_a"), ("ll_market", "closing_p_a")):
        p = df[src].to_numpy(dtype=float)
        df[col] = np.where(np.isnan(y) | np.isnan(p), np.nan, _ll(np.where(y == 1, p, 1 - p)))
    p = df["fdb_p_a"].to_numpy(dtype=float)
    df["ll_fdb"] = np.where(np.isnan(y) | np.isnan(p), np.nan, _ll(np.where(y == 1, p, 1 - p)))
    df["ll_method"] = [_ending_ll(r, "method") for r in df.itertuples()]
    df["ll_round"] = [_ending_ll(r, "round") for r in df.itertuples()]
    return df


def _ending_ll(r: Any, question: str) -> float:
    y = r.y
    raw = getattr(r, f"{question}_probs")
    group = r.r_method_group
    if pd.isna(y) or not isinstance(raw, str) or group not in prompt.METHODS:
        return math.nan
    probs = prompt.corrected(str(r.model), question, json.loads(raw))
    if question == "method":
        truth = f"{'a' if y == 1 else 'b'}_{group}"
    else:
        end = r.r_end_round
        truth = "decision" if group == "dec" else f"r{int(end)}" if not pd.isna(end) else ""
    return float(_ll(np.array([probs.get(truth, 0.0)]))[0])


def summary(df: pd.DataFrame) -> pd.DataFrame:
    """Accuracy, log loss and AUC per model, variant and timing, with the closing line and our
    win model on the same bouts."""
    cols = [
        "model",
        "variant",
        "timing",
        "n",
        "accuracy",
        "log_loss",
        "log_loss_raw",
        "auc",
        "market_accuracy",
        "market_log_loss",
        "market_auc",
        "fdb_accuracy",
        "fdb_log_loss",
        "fdb_auc",
        "method_log_loss",
        "round_log_loss",
    ]
    if df.empty:
        return pd.DataFrame(columns=cols)
    ok = df[df["y"].notna() & df["p_a"].notna() & df["closing_p_a"].notna()].copy()
    ok["timing"] = np.select(
        [ok["before_fight"], pd.to_datetime(ok["event_date"]).dt.year >= FDB_FROM_YEAR],
        [BEFORE, AFTER],
        AFTER_EARLY,
    )
    # Our win model's walk-forward predictions start in 2012, so earlier bouts are compared with
    # the closing line only.
    ok = ok[(ok["timing"] == AFTER_EARLY) | ok["fdb_p_a"].notna()]
    rows = []
    for (model, variant, timing), g in ok.groupby(["model", "variant", "timing"]):
        y = g["y"].to_numpy(dtype=float)

        def acc(p: np.ndarray, y: np.ndarray = y) -> float:
            decided = p != 0.5
            if not decided.any() or np.isnan(p).all():
                return math.nan
            return float(((p[decided] > 0.5) == (y[decided] == 1)).mean())

        p, mkt, fdb = (g[c].to_numpy(dtype=float) for c in ("p_a_cal", "closing_p_a", "fdb_p_a"))
        rows.append(
            {
                "model": prompt.MODELS.get(str(model), str(model)),
                "variant": prompt.VARIANT_LABELS.get(str(variant), str(variant)),
                "timing": timing,
                "n": len(g),
                "accuracy": acc(p),
                "log_loss": float(g["ll"].mean()),
                "log_loss_raw": float(g["ll_raw"].mean()),
                "auc": auc(p, y),
                "market_accuracy": acc(mkt),
                "market_log_loss": float(g["ll_market"].mean()),
                "market_auc": auc(mkt, y),
                "fdb_accuracy": acc(fdb),
                "fdb_log_loss": float(g["ll_fdb"].mean()),
                "fdb_auc": math.nan if np.isnan(fdb).any() else auc(fdb, y),
                "method_log_loss": float(g["ll_method"].mean()),
                "round_log_loss": float(g["ll_round"].mean()),
            }
        )
    rank = {
        v: i for i, v in enumerate([*prompt.VARIANT_LABELS.values(), BEFORE, AFTER, AFTER_EARLY])
    }
    out = pd.DataFrame(rows, columns=cols)
    return out.sort_values(
        ["timing", "variant", "model"],
        key=lambda s: s.map(rank) if s.name in ("timing", "variant") else s,
    ).reset_index(drop=True)


MEMORY_NOTE = (
    "Answers given after the fight with names shown (Stats + names, Names only) measure what the "
    "model remembers about the fight, not prediction: given names only, Jev 1.14 picked 75% of "
    "2008-2011 winners, beating the closing line. Only answers given before the fight test those "
    "variants fairly. Probabilities are corrected for overconfidence with one temperature per "
    "model, fitted on 200 bouts from 2008-2011."
)
