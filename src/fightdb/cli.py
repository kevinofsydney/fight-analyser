"""`fightdb` command line. Run `fightdb --help`."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from pathlib import Path
from typing import Annotated

import typer

from fightdb import errorlog
from fightdb.config import get_settings

log = logging.getLogger("fightdb.cli")

app = typer.Typer(
    help="Fight Analyser: UFC database, hypothesis lab and matchup projections.",
    no_args_is_help=True,
)
db_app = typer.Typer(help="Database utilities.", no_args_is_help=True)
hyp_app = typer.Typer(help="Run saved hypotheses.", no_args_is_help=True)
model_app = typer.Typer(help="Outcome models.", no_args_is_help=True)
dec_app = typer.Typer(
    help="Decision-model predictions through OpenRouter (needs OPENROUTER_API_KEY).",
    no_args_is_help=True,
)
app.add_typer(db_app, name="db")
app.add_typer(hyp_app, name="hypothesis")
app.add_typer(model_app, name="model")
app.add_typer(dec_app, name="decisions")


@app.callback()
def _main(verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False) -> None:
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    errorlog.install("cli")


def _print(obj: object) -> None:
    typer.echo(json.dumps(obj, indent=2, default=str))


@app.command()
def backfill(
    source: Annotated[
        str | None, typer.Option(help="fight_canon | greco (default: HISTORY_SOURCE)")
    ] = None,
    file: Annotated[
        Path | None, typer.Option(help="Use an already-downloaded canon.db or Greco CSV folder")
    ] = None,
    no_cards: Annotated[
        bool, typer.Option("--no-cards", help="Skip fetching upcoming cards")
    ] = False,
) -> None:
    """Download and import full fight history, then build all derived tables."""
    from fightdb.pipeline.refresh import run_refresh

    _print(
        run_refresh(get_settings(), kind="backfill", source=source, file=file, cards=not no_cards)
    )


@app.command()
def refresh(
    no_history: Annotated[
        bool, typer.Option("--no-history", help="Only refresh upcoming cards")
    ] = False,
    no_models: Annotated[
        bool, typer.Option("--no-models", help="Skip retraining outcome models")
    ] = False,
) -> None:
    """The daily job: new results, upcoming cards, card changes, projections."""
    from fightdb.pipeline.refresh import run_refresh

    _print(run_refresh(get_settings(), history=not no_history, train_models=not no_models))


@app.command()
def build(no_models: Annotated[bool, typer.Option("--no-models")] = False) -> None:
    """Rebuild derived tables (snapshots, projections, models) from the core tables."""
    from fightdb.db.conn import open_db
    from fightdb.pipeline.build import build_all

    with open_db(get_settings().db_path) as con:
        _print(build_all(con, train_models=not no_models))


@app.command()
def serve(port: int = 8501) -> None:
    """Start the Streamlit app."""
    home = Path(__file__).parent / "app" / "Home.py"
    raise SystemExit(
        subprocess.call(
            [sys.executable, "-m", "streamlit", "run", str(home), "--server.port", str(port)]
        )
    )


@db_app.command("init")
def db_init() -> None:
    """Create an empty database with the core schema."""
    from fightdb.db.conn import open_db

    path = get_settings().db_path
    with open_db(path):
        pass
    typer.echo(f"initialised {path}")


@db_app.command("status")
def db_status() -> None:
    """Row counts and the last few refresh runs."""
    from fightdb.db.conn import open_db

    with open_db(get_settings().db_path, read_only=True) as con:
        tables = [
            r[0]
            for r in con.execute(
                "SELECT table_name FROM information_schema.tables ORDER BY 1"
            ).fetchall()
        ]
        counts = {t: con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in tables}  # type: ignore[index]
        runs = con.execute(
            "SELECT run_id, kind, status, started_at, source, source_version, error FROM scrape_runs ORDER BY started_at DESC LIMIT 5"
        ).fetchall()
    _print({"tables": counts, "recent_runs": runs})


@hyp_app.command("run")
def hypothesis_run(
    path: Path, show_sweep: Annotated[bool, typer.Option("--sweep")] = False
) -> None:
    """Evaluate one hypothesis YAML file."""
    from fightdb.analytics import hypothesis, schema
    from fightdb.db.conn import open_db

    h = schema.load_hypothesis(path)
    with open_db(get_settings().db_path, read_only=True) as con:
        r = hypothesis.evaluate(con, h, keep_bouts=False)
        typer.echo(f"{h.title}\n  {r.verdict}")
        for w in r.warnings:
            typer.echo(f"  ! {w}")
        upcoming = hypothesis.matches_upcoming(con, h)
        if not upcoming.empty:
            typer.echo("  Applies to upcoming:")
            for row in upcoming.itertuples():
                typer.echo(
                    f"    - {row.fighter_name} vs {row.opp_name} ({row.event_name}, {row.event_date:%Y-%m-%d})"
                )
        if show_sweep and h.sweep:
            typer.echo(hypothesis.sweep(con, h).round(3).to_string(index=False))


@hyp_app.command("run-all")
def hypothesis_run_all() -> None:
    """Evaluate every hypothesis in the hypotheses/ folder."""
    import duckdb

    from fightdb.analytics import hypothesis, schema
    from fightdb.db.conn import open_db

    s = get_settings()
    failed = []
    with open_db(s.db_path, read_only=True) as con:
        for path, h in schema.load_all(s.hypotheses_dir):
            # One hypothesis the database can't answer (e.g. a column only a newer build has)
            # must not hide the others.
            try:
                r = hypothesis.evaluate(con, h, keep_bouts=False)
            except duckdb.Error as exc:
                logging.getLogger(__name__).warning("hypothesis %s failed: %s", path.name, exc)
                typer.echo(f"[{path.name}] {h.title}\n  ERROR: {exc}")
                failed.append(path.name)
                continue
            typer.echo(f"[{path.name}] {h.title}\n  {r.verdict}")
    if failed:
        typer.echo(f"{len(failed)} hypotheses failed: {', '.join(failed)}", err=True)
        raise typer.Exit(1)


@model_app.command("eval")
def model_eval() -> None:
    """Show walk-forward calibration results."""
    from fightdb.db.conn import open_db

    with open_db(get_settings().db_path, read_only=True) as con:
        df = con.execute(
            """SELECT model_name, test_year, n, round(brier, 4) AS brier, round(brier_model_on_market_rows, 4) AS brier_same_rows,
                      round(brier_market, 4) AS brier_market, n_market, round(accuracy, 3) AS accuracy,
                      round(log_loss, 4) AS log_loss
               FROM model_evals ORDER BY model_name DESC, test_year"""
        ).df()
    typer.echo(df.to_string(index=False))


def _decision_call(api_key: str):  # type: ignore[no-untyped-def]
    from fightdb.sources import http

    client = http.make_client(timeout=60.0)
    return client, lambda body: http.openrouter_decision(client, api_key, body)


def _require_key() -> str:
    key = get_settings().openrouter_api_key
    if not key:
        typer.echo("Set OPENROUTER_API_KEY in .env first.", err=True)
        raise typer.Exit(2)
    return key


@dec_app.command("predict")
def decisions_predict(
    budget: Annotated[
        float | None, typer.Option(help="USD cap (default: DECISIONS_REFRESH_BUDGET)")
    ] = None,
    days: Annotated[int, typer.Option(help="Cards up to this many days ahead")] = 14,
) -> None:
    """Ask the decision models about upcoming bouts not asked yet (what the refresh does)."""
    from datetime import UTC, datetime

    from fightdb.db.conn import open_db
    from fightdb.decisions import predict

    s = get_settings()
    client, call = _decision_call(_require_key())
    try:
        with open_db(s.db_path) as con:
            res = predict.predict_upcoming(
                con,
                call,
                s.decisions_refresh_budget if budget is None else budget,
                datetime.now(UTC).date(),
                days,
            )
    finally:
        client.close()
    _print({**res.as_counts(), "errors": res.errors[:10]})


@dec_app.command("backfill")
def decisions_backfill(
    budget: Annotated[float, typer.Option(help="USD cap for this run (required)")],
    date_from: Annotated[str, typer.Option("--from", help="First event date, YYYY-MM-DD")],
    date_to: Annotated[
        str | None, typer.Option("--to", help="Last event date (default: today)")
    ] = None,
    model: Annotated[
        list[str] | None, typer.Option(help="OpenRouter model ID (repeatable; default: all)")
    ] = None,
    variant: Annotated[
        list[str] | None, typer.Option(help="anon | named | names_only (default: all)")
    ] = None,
    limit: Annotated[int | None, typer.Option(help="At most this many bouts")] = None,
    yes: Annotated[bool, typer.Option("--yes", help="Don't ask before spending")] = False,
) -> None:
    """Ask the decision models about finished bouts. Opt-in and paid: never run it in CI.

    A full history is about 7,000 bouts x 3 models x 3 variants, roughly $8.
    """
    from datetime import date

    from fightdb.db.conn import open_db
    from fightdb.decisions import predict, prompt

    models = model or list(prompt.MODELS)
    variants = variant or list(prompt.VARIANTS)
    bad = [m for m in models if m not in prompt.MODELS] + [
        v for v in variants if v not in prompt.VARIANTS
    ]
    if bad:
        raise typer.BadParameter(f"unknown: {', '.join(bad)}")
    s = get_settings()
    key = _require_key()
    with open_db(s.db_path) as con:
        pairs = predict.load_pairs(
            con,
            "completed",
            date.fromisoformat(date_from),
            date.fromisoformat(date_to) if date_to else date.today(),
        )
        pairs = pairs[:limit] if limit else pairs
        jobs = predict.plan(con, pairs, models, variants)
        if not jobs:
            typer.echo("Nothing to ask: every bout in range is already answered.")
            return
        keys = prompt.stat_keys({r[0] for r in con.execute("DESCRIBE bout_sides").fetchall()})
        estimate = sum(predict.estimate_cost(j, keys) for j in jobs) / predict.ESTIMATE_MARGIN
        typer.echo(
            f"{len(jobs)} requests on {len(pairs)} bouts, about ${estimate:.2f} "
            f"(cap ${budget:.2f})."
        )
        if not yes and not typer.confirm("Spend it?"):
            raise typer.Exit(1)
        client, call = _decision_call(key)

        def progress(r: predict.RunResult) -> None:
            if r.asked % 200 < 4:
                typer.echo(f"  {r.asked}/{len(jobs)}  ${r.spent:.4f}", err=True)

        try:
            res = predict.run(con, jobs, call, budget, origin="backfill", progress=progress)
        finally:
            client.close()
    _print({**res.as_counts(), "errors": res.errors[:10]})


@dec_app.command("import")
def decisions_import(
    files: Annotated[list[Path], typer.Argument(help="fight-decisions-lab *.jsonl files")],
) -> None:
    """Load answers already paid for in the fight-decisions-lab backtest (no requests)."""
    from fightdb.db.conn import open_db
    from fightdb.decisions import predict

    with open_db(get_settings().db_path) as con:
        _print(predict.import_lab_runs(con, files))


@dec_app.command("eval")
def decisions_eval() -> None:
    """Accuracy, log loss and AUC per model and variant, against the closing line and our win
    model on the same bouts."""
    import pandas as pd

    from fightdb.db.conn import open_db
    from fightdb.decisions import evaluate

    with open_db(get_settings().db_path, read_only=True) as con:
        table = evaluate.summary(evaluate.scored(con))
    if table.empty:
        typer.echo("No scored decision-model answers yet.")
        return
    with pd.option_context("display.width", 200, "display.max_columns", 30):
        typer.echo(table.round(3).to_string(index=False))
    typer.echo("\n" + evaluate.MEMORY_NOTE)


@app.command()
def errors(
    since: Annotated[
        str | None,
        typer.Option(help="Only entries at or after this ISO date/time, e.g. 2026-10-29"),
    ] = None,
    raw: Annotated[
        bool, typer.Option("--json", help="Print raw entries, one JSON per line")
    ] = False,
    full: Annotated[
        bool, typer.Option("--full", help="Include the latest traceback per error")
    ] = False,
) -> None:
    """Show logged errors, grouped by cause (newest first). Start here when something broke."""
    entries = errorlog.read_entries(Path(get_settings().log_dir))
    if since:
        entries = [e for e in entries if e.get("ts", "") >= since]
    if raw:
        for e in entries:
            typer.echo(json.dumps(e, default=str))
        return
    if not entries:
        typer.echo(f"No errors logged in {get_settings().log_dir}.")
        return
    for g in errorlog.summarise(entries):
        e = g["latest"]
        what = f"{e['exc_type']}: {e['exc_message']}" if e.get("exc_type") else e["message"]
        typer.echo(
            f"[{g['fingerprint']}] x{g['count']}  last {g['last_seen']}  first {g['first_seen']}\n"
            f"  {e['process']} {e.get('context') or ''}\n  {what}\n  at {e.get('origin')}"
        )
        if full and e.get("traceback"):
            typer.echo("  " + e["traceback"].rstrip().replace("\n", "\n  "))
        typer.echo("")


def main() -> None:
    """Console entry point: records any uncaught exception in the error log, then re-raises."""
    command = next((a for a in sys.argv[1:] if not a.startswith("-")), None)
    with errorlog.context(command=command):
        try:
            app()
        except SystemExit:
            raise
        except BaseException as exc:
            if not errorlog.was_logged(exc):
                errorlog.install("cli")
                log.exception("uncaught exception in `fightdb %s`", command)
            raise


if __name__ == "__main__":
    main()
