"""Ask the decision models about bouts and store their answers in `decision_predictions`.

Upcoming bouts are predicted by the daily refresh when `OPENROUTER_API_KEY` is set. Historical
bouts only through the explicit `fightdb decisions backfill --budget ...` command: a full backfill
is about 7,000 bouts x 3 models x 3 variants, roughly $8.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from fightdb.db.conn import table_exists
from fightdb.decisions import prompt
from fightdb.sources.http import DecisionsError

log = logging.getLogger(__name__)

# Upcoming cards further out than this are left for a later refresh, when the card is firmer.
UPCOMING_DAYS = 14
# Characters per input token, measured on Jev (errs high), and a margin for the budget check.
CHARS_PER_TOKEN = 1.7
ESTIMATE_MARGIN = 1.5

Call = Callable[[dict[str, Any]], dict[str, Any]]


@dataclass
class Job:
    bout_id: str
    model: str
    variant: str
    a: dict[str, Any]
    b: dict[str, Any]
    market_p_a: float | None = None
    model_p_a: float | None = None

    def body(self, keys: list[str]) -> dict[str, Any]:
        return {
            "model": self.model,
            "state": prompt.build_state(self.a, self.b, keys, self.variant),
            "questions": prompt.build_questions(int(self.a["scheduled_rounds"])),
        }


@dataclass
class RunResult:
    asked: int = 0
    stored: int = 0
    refused: int = 0
    errors: list[str] = field(default_factory=list)
    spent: float = 0.0
    skipped_for_budget: int = 0

    def as_counts(self) -> dict[str, Any]:
        return {
            "decision_predictions": self.stored,
            "decision_refusals": self.refused,
            "decision_errors": len(self.errors),
            "decision_cost_usd": round(self.spent, 6),
            "decision_skipped_for_budget": self.skipped_for_budget,
        }


def _num(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except TypeError, ValueError:
        return None
    return None if f != f else f


def load_pairs(
    con: duckdb.DuckDBPyConnection,
    status: str,
    date_from: date | None = None,
    date_to: date | None = None,
    bout_ids: list[str] | None = None,
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """(A row, B row) per bout from `bout_sides`, in the order shown to the models.

    Completed bouts are limited to wins by KO/TKO, submission or decision, as in the lab.
    """
    if not table_exists(con, "bout_sides"):
        return []
    sql = "SELECT * FROM bout_sides WHERE status = ? AND scheduled_rounds IN (3, 5)"
    params: list[Any] = [status]
    if status == "completed":
        sql += " AND method_group IN ('ko_tko', 'sub', 'dec') AND result IN ('W', 'L')"
    if date_from is not None:
        sql += " AND CAST(event_date AS DATE) >= ?"
        params.append(date_from)
    if date_to is not None:
        sql += " AND CAST(event_date AS DATE) <= ?"
        params.append(date_to)
    if bout_ids is not None:
        sql += " AND bout_id IN (SELECT unnest(?))"
        params.append(bout_ids)
    sql += " ORDER BY event_date, card_order, bout_id, is_a DESC"
    df = con.execute(sql, params).df()
    pairs = []
    for bout_id, g in df.groupby("bout_id", sort=False):
        if len(g) != 2:
            continue
        rows = g.to_dict("records")
        first = prompt.shown_as_a(str(bout_id), bool(rows[0]["is_a"]))
        pairs.append((rows[0], rows[1]) if first else (rows[1], rows[0]))
    return pairs


def upcoming_market(con: duckdb.DuckDBPyConnection, bout_ids: list[str]) -> dict[tuple, float]:
    """Vig-free chance per (bout, fighter) from the median current price across bookmakers."""
    if not bout_ids or not table_exists(con, "upcoming_odds"):
        return {}
    rows = con.execute(
        """SELECT bout_id, fighter_id, median(decimal_odds) FROM upcoming_odds
           WHERE bout_id IN (SELECT unnest(?)) GROUP BY 1, 2""",
        [bout_ids],
    ).fetchall()
    by_bout: dict[str, list[tuple[str, float]]] = {}
    for bout_id, fighter_id, odds in rows:
        by_bout.setdefault(bout_id, []).append((fighter_id, float(odds)))
    out: dict[tuple, float] = {}
    for bout_id, quotes in by_bout.items():
        if len(quotes) != 2 or any(o <= 1 for _, o in quotes):
            continue
        inv = [1 / o for _, o in quotes]
        for (fighter_id, _), q in zip(quotes, inv, strict=True):
            out[(bout_id, fighter_id)] = q / sum(inv)
    return out


def plan(
    con: duckdb.DuckDBPyConnection,
    pairs: Iterable[tuple[dict[str, Any], dict[str, Any]]],
    models: Iterable[str] = tuple(prompt.MODELS),
    variants: Iterable[str] = prompt.VARIANTS,
    market: dict[tuple, float] | None = None,
) -> list[Job]:
    """Jobs for every (bout, model, variant) not answered yet."""
    done = {
        (b, m, v)
        for b, m, v in con.execute(
            "SELECT bout_id, model, variant FROM decision_predictions"
        ).fetchall()
    }
    market = market or {}
    jobs = []
    for a, b in pairs:
        bout_id = str(a["bout_id"])
        mkt = market.get((bout_id, a["fighter_id"]))
        if mkt is None and a.get("status") == "completed":
            mkt = _num(a.get("self_implied_prob"))
        for variant in variants:
            for model in models:
                if (bout_id, model, variant) in done:
                    continue
                jobs.append(Job(bout_id, model, variant, a, b, mkt, _num(a.get("self_p_win"))))
    return jobs


def estimate_cost(job: Job, keys: list[str]) -> float:
    chars = len(json.dumps(job.body(keys), default=str))
    return chars / CHARS_PER_TOKEN / 1e6 * prompt.PRICES.get(job.model, 0.1) * ESTIMATE_MARGIN


def _record(job: Job, resp: dict[str, Any], origin: str, now: datetime) -> tuple[Any, ...]:
    answers = resp.get("answers") or {}
    rounds = int(job.a["scheduled_rounds"])
    winner = prompt.choice_probs(answers.get("winner"), ["A", "B"])
    method = prompt.choice_probs(answers.get("method"), prompt.METHOD_OPTIONS)
    rnd = prompt.choice_probs(answers.get("round"), prompt.round_options(rounds))
    usage = resp.get("usage") or {}
    return (
        job.bout_id,
        job.model,
        job.variant,
        pd.Timestamp(job.a["event_date"]).date(),
        job.a["fighter_id"],
        job.b["fighter_id"],
        job.a.get("fighter_name"),
        job.b.get("fighter_name"),
        rounds,
        winner["A"] if winner else None,
        json.dumps(method) if method else None,
        json.dumps(rnd) if rnd else None,
        job.market_p_a,
        job.model_p_a,
        usage.get("input_tokens"),
        _num(usage.get("cost")),
        resp.get("model"),
        prompt.PROMPT_VERSION,
        origin,
        now,
    )


_INSERT = "INSERT OR IGNORE INTO decision_predictions VALUES (" + ", ".join(["?"] * 20) + ")"


def run(
    con: duckdb.DuckDBPyConnection,
    jobs: list[Job],
    call: Call,
    budget: float,
    origin: str,
    workers: int = 4,
    now: Callable[[], datetime] | None = None,
    progress: Callable[[RunResult], None] | None = None,
) -> RunResult:
    """Send the jobs, `workers` at a time, and store each answer as it arrives.

    Stops before a batch whose estimated cost would take the spend past `budget`; the spend
    counts the exact `usage.cost` OpenRouter returns for each answer, and after the first batch
    each estimate is at least the dearest real answer so far (times a margin).
    """
    clock = now or (lambda: datetime.now(UTC).replace(tzinfo=None))
    available = (
        {r[0] for r in con.execute("DESCRIBE bout_sides").fetchall()}
        if table_exists(con, "bout_sides")
        else set()
    )
    keys = prompt.stat_keys(available or None)
    result = RunResult()
    pending = list(jobs)
    # The dearest real answer per model so far: the size-based estimate can run low.
    dearest: dict[str, float] = {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        while pending:
            batch = pending[:workers]
            estimate = sum(
                max(estimate_cost(j, keys), dearest.get(j.model, 0.0) * ESTIMATE_MARGIN)
                for j in batch
            )
            if result.spent + estimate > budget:
                result.skipped_for_budget = len(pending)
                log.warning(
                    "decision models: budget $%.2f reached after $%.4f; %d requests left",
                    budget,
                    result.spent,
                    len(pending),
                )
                break
            pending = pending[workers:]
            bodies = [j.body(keys) for j in batch]
            futures = [pool.submit(call, body) for body in bodies]
            for job, fut in zip(batch, futures, strict=True):
                result.asked += 1
                try:
                    resp = fut.result()
                except DecisionsError as exc:
                    result.errors.append(f"{job.model} {job.variant} {job.bout_id}: {exc}")
                    log.warning("decision model failed: %s", result.errors[-1])
                    continue
                row = _record(job, resp, origin, clock())
                cost = row[15] or 0.0
                result.spent += cost
                dearest[job.model] = max(dearest.get(job.model, 0.0), cost)
                if row[9] is None:
                    result.refused += 1
                con.execute(_INSERT, list(row))
                result.stored += 1
            if progress:
                progress(result)
    return result


def predict_upcoming(
    con: duckdb.DuckDBPyConnection,
    call: Call,
    budget: float,
    today: date,
    days: int = UPCOMING_DAYS,
) -> RunResult:
    """Every scheduled bout in the next `days` days that hasn't been asked yet."""
    pairs = load_pairs(con, "scheduled", today, today + timedelta(days=days))
    market = upcoming_market(con, [str(a["bout_id"]) for a, _ in pairs])
    return run(con, plan(con, pairs, market=market), call, budget, origin="refresh")


def import_lab_runs(con: duckdb.DuckDBPyConnection, paths: Iterable[Path]) -> dict[str, int]:
    """Load answers already paid for in the fight-decisions-lab (runs/*.jsonl and
    forward/<date>/predictions.jsonl). Bouts missing from `bout_sides` are skipped."""
    records = []
    for path in paths:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                if "answers" in rec and rec.get("model") in prompt.MODELS:
                    records.append(rec)
    ids = sorted({str(r["bout_id"]) for r in records})
    pairs = {}
    for status in ("completed", "scheduled"):
        for a, b in load_pairs(con, status, bout_ids=ids):
            pairs[str(a["bout_id"])] = (a, b)
    missing = 0
    rows = []
    for rec in records:
        pair = pairs.get(str(rec["bout_id"]))
        if pair is None or rec.get("variant") not in prompt.VARIANTS:
            missing += 1
            continue
        a, b = pair
        mkt = _num(rec.get("mkt_p_a"))
        if mkt is None and a.get("status") == "completed":
            mkt = _num(a.get("self_implied_prob"))
        job = Job(str(rec["bout_id"]), rec["model"], rec["variant"], a, b, mkt, None)
        job.model_p_a = _num(rec["fdb_p_a"]) if "fdb_p_a" in rec else _num(a.get("self_p_win"))
        when = rec.get("predicted_at") or rec.get("ts")
        ts = (
            pd.Timestamp(when).tz_convert(None).to_pydatetime()
            if when
            else datetime.now(UTC).replace(tzinfo=None)
        )
        resp = {
            "answers": rec["answers"],
            "usage": rec.get("usage"),
            "model": rec.get("served_model"),
        }
        rows.append(_record(job, resp, "import", ts))
    before = _count(con)
    if rows:
        cols = [r[0] for r in con.execute("DESCRIBE decision_predictions").fetchall()]
        frame = pd.DataFrame(rows, columns=cols)
        con.register("_imported", frame)
        try:
            con.execute("INSERT OR IGNORE INTO decision_predictions SELECT * FROM _imported")
        finally:
            con.unregister("_imported")
    return {"records": len(records), "imported": _count(con) - before, "not_found": missing}


def _count(con: duckdb.DuckDBPyConnection) -> int:
    row = con.execute("SELECT count(*) FROM decision_predictions").fetchone()
    return int(row[0]) if row else 0
