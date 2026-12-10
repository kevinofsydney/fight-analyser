# Next Tasks

Updated 2026-11-20. This is the handoff file: read it after [AGENTS.md](../AGENTS.md) and [PRD.md](PRD.md). It says what exists, what's verified, and what is left to build, in task-sized pieces.

## Where things stand

- **v1 is built.** Every phase in [BUILD_PLAN.md](BUILD_PLAN.md) (0–9) is implemented, and every row in [DECISIONS.md](DECISIONS.md) is decided.
- **Python 3.14** (`.python-version`, `requires-python >=3.14`, Docker `python:3.14-slim`). The code uses 3.14-only syntax (PEP 758 `except A, B:`), so it won't run on 3.12 or 3.13.
- **Live app:** https://fight-analyser.streamlit.app/ (Streamlit Community Cloud, deployed from `main`, `src/fightdb/app/Home.py`). The password gate (`APP_PASSWORD`) shows on Home, SQL and Status, and nothing loads before the password is entered.
- **Data:** the GitHub Actions "Daily refresh" builds `fightdb.duckdb` and publishes it to the `data-latest` release, and the app downloads it via `DATA_RELEASE_URL`. The DB holds about 9,000 UFC bouts and 71,518 judge round scores.
- **Quality:** CI on `main` runs lint, formatting checks, type checking, offline tests, secret scanning and a Docker build. Branch protection is on for `main`.
- **Owner workflow:** agents may merge their changes after required checks pass; the owner will not review code.
- **Upcoming odds:** The Odds API integration supplies upcoming bookmaker prices when `ODDS_API_KEY` is configured in GitHub Actions. Historical closing odds need no key.
- **Fight wear:** recorded prior UFC strikes and knockdowns absorbed, high-absorption fight counts, recent exposure, last KO loss and five-round-war features are implemented. Incomplete round-stat histories remain unknown. Per the owner, do not add these and related November 2026 hypothesis features to prediction models or evaluate them for model improvement.
- **Licence:** MIT.

**Windows without `make`:** run `make check` as:
```bash
export PYTHONPATH=src
uv run ruff check src tests scripts && uv run ruff format --check src tests scripts && uv run mypy src && uv run pytest -q
```

Run the app locally with `uv run streamlit run src/fightdb/app/Home.py` (http://localhost:8501; no password unless `APP_PASSWORD` is set in `.env`).

---

## Owner checks (human only, about 5 minutes)

1. **Sign in to the live app** and open **Status**. The last refresh run should be `ok` and recent (within about 36 h), and the table sizes should be non-zero. If the page shows a `SyntaxError`, the Streamlit app was created with an older Python. Streamlit can't change the Python version of an existing app, so delete the app and redeploy it with Python 3.14 (DEPLOYMENT.md §B4).
2. **Keep secrets out of git.** `APP_PASSWORD` and `DATA_RELEASE_URL` live in Streamlit → app → Settings → Secrets. For optional upcoming odds, add `ODDS_API_KEY` to GitHub Actions repository secrets; do not paste it into chat or commit it.

---

## What's left to build

Pick one task, branch `task/<ID>-<short-name>`, one PR per task (AGENTS.md). Difficulty: 🟢 mechanical, 🟡 moderate judgement, 🔴 needs careful reasoning and close review. None of these blocks using the app today.

### Hardening and ops

| ID | Task | Files | Done when | |
|----|------|-------|-----------|--|
| H1 | **Live-app smoke check.** A scheduled workflow (daily, after the refresh) that GETs https://fight-analyser.streamlit.app/ and fails if the status isn't 200. Streamlit apps sleep; a GET wakes them, so allow about 60 s and one retry. Don't send the password. | `.github/workflows/app-smoke.yml` | Workflow runs green on `workflow_dispatch`; README links the badge | 🟢 |
| H2 | **Stale-data alert.** If the newest `scrape_runs` row with `status='ok'` is older than 36 h when the refresh workflow ends, open (or update) a GitHub issue, reusing the canary's issue step. | `.github/workflows/refresh.yml` | Simulated by pointing it at an old DB in a test job, or verified by a dry-run flag | 🟢 |
| H3 | **README screenshots** (T9.5 leftover): Home, Bout, Hypothesis Lab, from a local run. PNGs under `docs/img/`, each under 300 KB. | `README.md`, `docs/img/*` | Images render on GitHub | 🟢 |
| H4 | **Homelab deploy check** (T8.1). The compose files exist but haven't been run on real hardware since the 3.14 upgrade: `docker compose -f deploy/docker-compose.yml up -d --build`, then open :8501 and check Status. | none unless it breaks | App and refresher containers healthy | 🟢 (needs the owner's box) |
| H5 | **Performance check (NFR-4).** Time every saved hypothesis and the six ad-hoc queries on the Bout page against the full DB; anything over 2 s gets an index or a materialised column. Add a slow-marked benchmark test. | `src/fightdb/analytics/*`, `tests/analytics/test_perf.py` | Each hypothesis is under 2 s on a laptop | 🟡 |

### New hypothesis features (from the question catalogue, [ANALYSIS_IDEAS.md](ANALYSIS_IDEAS.md) §4)

These questions can't be asked in the Hypothesis Lab yet because the feature column doesn't exist. Each task adds point-in-time columns to `fighter_snapshots` / `bout_sides`, plus a `stat_meta.py` entry. **`stat_meta.py` is a contract file:** the task owns it, so say so in the PR. Every new feature needs a look-ahead test like `test_future_fights_never_change_past_snapshots`.

| ID | Question | What to add | |
|----|----------|-------------|--|
| F1 | 17, 29: home-country advantage | `fighters.nationality` exists; assess source coverage and historical provenance, parse event country, and add `self_is_home` only where the comparison is reliable. | 🟡 |
| F2 | 18: altitude | Add `events.altitude_m` from a small committed lookup of venue cities (Mexico City, Denver, Salt Lake City and others above 1,500 m) in `data/overrides/altitude.yaml`, plus a `high_altitude` flag on `bout_sides`. | 🟢 |
| F4 | 11, 13: after a KO loss | The previous-fight KO/TKO loss flag and quick-turnaround hypothesis exist as `self_last_ko_loss`; the count of KO losses over the last three fights remains to be added. | 🟢 |
| F5 | 22: who fades | `self_fade_ratio` = last-round vs first-round sig strikes per minute over prior fights, shrunk like the other rates. | 🟡 |
| F6 | 21, 23, 24: in-fight dynamics | These condition on what happens *during* the bout (won round 1, early takedown, more control time), so they aren't pre-fight features. Add a `bout_round_sides` view (one row per bout, fighter and round, with round winner on strikes and judges' round score where available), and a SQL-page example for each question. Don't add these to the hypothesis feature list, because they'd leak the result. | 🟡 |
| F7 | 6: wrestler vs striker | `self_style` ∈ {wrestler, striker, balanced}, from point-in-time `idx_wrest_off` vs `idx_str_off` (document the thresholds in ANALYSIS_IDEAS.md). Categorical, so the hypothesis condition builder needs an `in` operator if it doesn't have one. | 🟡 |

### Modelling (careful, needs review)

| ID | Task | |
|----|------|--|
| M1 | **Decision-label watch.** In the method model, big favourites winning on points are under-predicted (0.5–0.6 bin: 53% predicted, 64% observed, n=47). Once that bin has 100+ fighters in the last three test years and is still off by more than 5 pp, the gate hides only the decision label. Try adding `self_p_win` as a feature to the method model and compare walk-forward log loss; keep it only if log loss improves and every method stays calibrated. | 🔴 |
| M7 | **Done 2026-11-20 (M14).** The KO label gate failed because the method model only saw UFC finish rates. Adding all-promotion finish shares fixed it: every method gate now passes. | ✅ |
| M2 | **Market comparison for upcoming bouts.** The Odds API feed and bookmaker prices are implemented. A calculated model-versus-market implied-probability comparison is not implemented. | 🔴 |
| M3 | **Multi-variable hypotheses** (PRD §10): logistic regression with covariates, so "older by 8+ years" can be tested controlling for Elo gap. Add an optional `controls:` list to the hypothesis YAML schema (a contract change in `analytics/schema.py`); report the adjusted odds ratio and CI. | 🔴 |
| M4 | **Insight finder** (PRD §10): scan every numeric feature × outcome, report effects with Benjamini–Hochberg FDR correction. CLI first (`fightdb hypothesis scan`), page later. | 🔴 |

### Out of scope unless the owner asks

Other promotions (PFL, ONE), gradient-boosted models, live fight-night updates, user accounts (PRD §2 non-goals). Do not add the November 2026 fight-wear and related hypothesis features to prediction models or evaluate them for model improvement unless the owner changes this instruction (AGENTS.md).

---

## Known quirks

- **Desktop-app sandbox (Windows):** `uv python install` can fail with "Missing expected target directory for Python minor version link", because the packaged app redirects `AppData\Roaming`. Point uv at the downloaded interpreter: `UV_PYTHON=C:/Users/<you>/AppData/Roaming/uv/python/cpython-3.14.6-windows-x86_64-none/python.exe uv sync`. A normal terminal isn't affected.
- **A running local app locks `.venv`:** stop Streamlit before `uv sync`.
- **Some upcoming debutants are unmatched**, which is expected (Status page). Add a line to `data/overrides/fighter_identity.yaml` only for a fighter with UFC history.
- **GitHub cron starts late:** the 11:00 UTC refresh has been starting between 16:30 and 18:30 UTC.

---

## Done on 2026-11-09

| ID | What changed |
|----|--------------|
| N1 | Every text file read/write uses `encoding="utf-8"` (4 tests failed on Windows). |
| N2 | Canary (issue #1): upstream control-time disagreements, not an adapter bug. The cross-source test tolerates ≤5 s drift and `max(2, 1%)` differing rows. |
| N3 | Actions on Node 24: `actions/checkout@v7`, `astral-sh/setup-uv@v10.3.3`, `gitleaks/gitleaks-action@v3`. |
| N4 | New tests: download client, stats edge cases, schema, backfill idempotency and failover, notifications, hypothesis outcomes. |
| N5 | Data-quality gate before the DB swap (`pipeline/quality.py`, `DQ_*` settings). |
| N6 | Method model evaluated walk-forward; labels gated per method on `outcome.is_calibrated`. The gate counts each "wins by X" probability once (an earlier version double-counted it). |
| N7 | `idx_sub_def` (submission defence index). |
| N8 | `self/opp_days_notice` and `_short_notice`; example `short-notice.yaml`. |
| N9 | Identity overrides (Duclos, Osmanli); the card diff no longer reports a newly identified fighter as a change. |
| N10 | Wikipedia fallback for upcoming cards (adds bouts, never cancels). |
| N11 | README walkthrough, docs refresh. |
| S1 | Strength-of-schedule adjustment (Brier 0.2334 → 0.2322); walk-forward shrinkage priors (look-ahead fix). |
| S2 | Judge scores imported (`judge_scores`, `judge_rounds` view). |
| S3 | Method-model features (log loss 1.6334 → 1.6237). |
| R1 | A failing saved hypothesis is reported and skipped instead of breaking `run-all`, the Saved Hypotheses page or the Bout page (PR #3). |
| P1 | Python 3.12 → 3.14 (PR #4). |
| D1 | Public app deployed to Streamlit Community Cloud with `APP_PASSWORD` set. |

## Later changes on 2026-11-09

| PR | What changed |
|----|--------------|
| #6 | Human-readable dates, Fighter history navigation, per-round fight statistics and pre-fight Elo on Bout. |
| #7 | Fight-wear features and profile, division move direction and stance flags, and saved age, size, debut and fight-wear hypotheses. |
| #8 | Hypothesis start-date picker through today, Bout reset and model-input explanation. |
| #9 | Paginated matching historical fighter-sides in Saved Hypotheses, with links to bouts. |
| #10 | Hoverable outcome plots and descriptive one-variable logistic fits for saved hypotheses; matching or all eligible population. |
| #11 | Historical closing odds display and optional daily Australian bookmaker quotes from The Odds API. |
| #12 | Selecting a Home card row opens the corresponding Bout page. |
| #13 | Side-by-side Bout cards with ESPN portraits when available, current records, odds and physical details. Rank, weigh-in weight and gym remain unavailable. |

## Win-model experiments on 2026-11-10

Walk-forward win model, A side of each decided bout. Log loss 2012+ / 2020+ (baseline 0.6556 / 0.6452). The closing line's Brier score is 0.2096 on the same rows.

| Tried | Result |
|-------|--------|
| Opponent adjustment squared (`ratings.SOS_POWER = 2`) | **Shipped.** 0.6548 / 0.6437, accuracy 60.9% → 61.2% / 62.0% → 62.4%; every calibration gate still passes. 1.5 and 3 were close; 0 (no adjustment) was worst (0.6583). |
| Stronger or weaker shrinkage (k × 0.5, 2, 4) | No change (±0.0007). The estimated priors are about right. |
| Recency weighting (4-year half-life) on top of the above | 0.6540 / 0.6440, better, but the KO and decision gates then fail. Their top bins (KO 0.3–0.4, decision 0.4–0.5) were already under-confident and slipped past the 5-point limit, so those labels would disappear. Not shipped. Worth retrying once the method split's under-confidence is fixed (stronger method-model C did not help). |
| Age hinges (over 30 / 32 / 34), logistic C 0.05–5 | No change. |
| Gradient boosting (HistGradientBoosting, mirrored for symmetry) | Worse on 2020+ (0.6490+). Its apparent gain on 2012+ came from **missing reach**: fighters with no recorded reach win 4–6% of bouts before 2020 because short careers never got measured. That is hindsight, not a usable signal. Don't add missing-value flags for profile fields. |

## All-promotion rating on 2026-11-11

Same walk-forward test as above (log loss 2012+ / 2020+, accuracy 2012+ / 2020+). The closing line scores 0.6063 / 0.5985 on the same bouts.

| Model | Log loss | Accuracy |
|-------|----------|----------|
| Before | 0.6548 / 0.6437 | 61.2% / 62.4% |
| **Shipped:** + `diff_pro_elo`, `diff_pro_fights`, `diff_pro_win_pct` | **0.6402 / 0.6305** | **63.6% / 64.8%** |

- **Why it works:** the model's gap to the bookmaker was largest in bouts with a UFC debutant (0.664 vs 0.569), where UFC-only inputs know nothing. Debutants have a median of 10 earlier pro fights in fight-canon-db. On those bouts log loss falls to about 0.643; bouts between two 6+ fight veterans do not change.
- **Rating choices:** a flat K of 32 over all promotions gave 0.6504 for the rating alone; K = 20 + 40·exp(−fights/10) gave 0.6468. The second was picked from five variants on the test years, so some of its edge over the flat K is optimistic. Paired bootstrap interval for the whole change: −0.0144 [−0.0188, −0.0101].
- **Method model:** it gets the same three inputs (log loss 1.6207 → 1.6023). The submission and decision gates pass; the KO gate fails (task M7).
- **Versus the market:** stacked on the closing line, the old model improved log loss by 0.0013 and the new one by about 0.0025.
- **UFC-only Elo** now carries almost no weight but stays in: the app shows it and it is the fallback when pro history is unknown.

Tried at the same time, no gain (all within ±0.002, intervals spanning zero): log-ratio indices, offence × defence products, UFC win %, log UFC fights, age² over 30, layoff, height, pace index. "Offence minus the opponent's defence" differences are exactly a sum of two inputs the model already has. Median-filling the method model's missing finish and distance rates left log loss unchanged and broke two gates.

## Debutants linked to their pro history on 2026-11-12 (M6)

A scheduled fighter with no UFC bout is now matched to the fighter of the same name in `pro_fights`, so the all-promotion rating, pro record and (where the source has it) date of birth are known before their debut. Names come from the new `pro_fighters` table: every spelling fight-canon-db holds for each fighter in `pro_fights`.

- **Rule** (`sources/identity.py`): same name in any word order, last pro fight within 3 years, and wins and losses each within 3 of the record ESPN lists. Exactly one such fighter is linked; anything else is left alone. No fuzzy matching.
- **Replay on the 1,376 UFC debutants of 2015–2026** (name and activity window only): 1,326 had one candidate, all correct. 39 had several, and 38 of those were settled correctly by the record. 9 had been inactive for more than 3 years, 2 had no earlier fights and 1 stayed ambiguous. None was linked to the wrong person. A 2-year window gave two wrong links; a 5-year window none, with 54 ambiguous instead of 39.
- **Live cards on 2026-11-12:** 11 of 13 debutants linked. Their listed records matched ours exactly or by one to three wins.
- **Not linked, needs a person:** when ESPN's record is far from ours (Bo Hyun Park: ESPN 0-1, ours 10-3; Jiniushiyue: ESPN 13-4, ours 17-4) or two namesakes fit. The Status page lists each with its candidates (name, record, last fight, ID); confirm one by adding the ESPN athlete ID and that ID to `data/overrides/fighter_identity.yaml`.
- **IDs:** the link uses whatever ID `pro_fights` has. That is a UFC Stats ID when the source already knows it, otherwise `fc-fighter:<n>`, which is followed to the UFC Stats ID after the debut.
- **Owner decision, 2026-11-13:** the Bo Hyun Park and Jiniushiyue candidates are not the same people as the scheduled fighters, so neither gets an override. The record check was right to hold them back.

## My picks on 2026-11-12

| ID | What changed |
|----|--------------|
| M8 | **My picks page.** The owner enters a winner and a confidence (50–99%) per upcoming bout; picks are stored in a SQLite file at `PICKS_PATH` (default `data/picks.sqlite`, `/data/picks.sqlite` in Docker) because the app opens the database read-only and the refresh replaces it. Each pick records the model's and bookmakers' numbers at save time. Picks lock once the event date has passed (the event day itself stays open, since the feed has no start time). Results are matched to the finished bout by the two fighters within 3 days, as the bout ID changes when the result arrives. Not yet done: showing the pick on the Bout page, method picks, and using the picks as a model input (needs a few hundred scored picks first). |

## Performance rating on 2026-11-13 (M9)

A second Elo, `perf_elo`, scored on how much of each fight a fighter won instead of win or loss, added to the win and method models as `diff_perf_elo`. Same walk-forward test as above (log loss 2012+ / 2020+, accuracy 2012+ / 2020+). The closing line scores 0.6063 on the 2012+ bouts that have one.

| Model | Log loss | Accuracy |
|-------|----------|----------|
| Before | 0.6402 / 0.6305 | 63.6% / 64.8% |
| **Shipped:** + `diff_perf_elo` | **0.6367 / 0.6292** | **64.0% / 64.6%** |

- **Size of the gain:** paired bootstrap interval for 2012+ is −0.0035 [−0.0059, −0.0012]. For 2020+ alone it is −0.0013 [−0.0044, +0.0020], which is not distinguishable from zero. About a quarter of the all-promotion rating's gain.
- **Share of a fight:** for a decision, the mean share of rounds won. A round's share comes from the judges' cards (before point deductions) where we have them, about 40–75% of bouts depending on the year, otherwise from a fixed logistic on the round's stat leads (`ratings.ROUND_WEIGHTS`). For a finish, rounds before the last count as fought and the finisher takes the last round and all unfought ones. Disqualifications and bouts with no round data use the plain result.
- **Round model:** fitted once on the 787 scored rounds before 2012, so it never sees a test year. It picks the judges' round winner in 83% of 11,360 rounds from 2012. Fitting it on all years instead gave 84%.
- **K = 96.** 96, 150 and 250 gave 0.6361, 0.6358 and 0.6359 in the prototype; 24 and 48 gave 0.6387 and 0.6375. Chosen on the test years, like the all-promotion K.
- **Judges' cards matter:** the same rating from stat leads alone gave 0.6376 at K = 96.
- **Method model:** log loss 1.6023 → 1.5986. Submission and decision gates pass; the KO gate still fails (M7).
- **UFC-only Elo:** dropping `diff_elo` once `diff_perf_elo` is in gives 0.6376 / 0.6291, so it still adds a little and stays.

Tried at the same time, no better: starting the rating from the all-promotion Elo at debut (0.6363 at half weight, 0.6371 in full), a faster K for a fighter's first fights (0.6369), an exponentially weighted mean of past fight shares instead of a rating (0.6388 to 0.6398), and that mean on top of the rating (0.6364). Blending the share half-and-half with the plain result scored the same as the share alone.

Not done: non-UFC fights carry no round data, so this rating starts at 1500 on UFC debut.


## Previous cards and momentum on 2026-11-20 (M10)

**Previous cards page** (`app/pages/12_Previous_Cards.py`, scoring in `app/past_cards.py`): for each finished card, who the model and the bookmakers picked, who won and how, the model's chance for the winner and its likeliest of the six endings, plus a table of recent cards with hit rates and Brier scores. The numbers are the walk-forward ones (model trained on every fight before that year), not an archive of what the app showed before the fight, which used a model that also knew that year's earlier fights. Finished bouts have no card position, so title and five-round bouts are listed first. The Value Picks cumulative chart now labels each year.

**Momentum experiment** (`scripts/momentum_experiment.py`, run against the 2026-11-19 release rebuilt with M9). Fighter-sides of decided UFC bouts, 2012+; "last results" are earlier UFC bouts, newest first.

| Last results | Fighters | Won | Model expected | Bookmakers expected |
|---|---|---|---|---|
| W | 6,653 | 52.8% | 52.2% | 52.3% |
| L | 5,370 | 47.9% | 47.8% | 48.2% |
| WW | 3,331 | 55.6% | 54.2% | 54.7% |
| LL | 1,684 | 45.7% | 45.2% | 44.9% |
| WWW | 1,766 | 55.9% | 55.4% | 56.1% |
| LLL | 431 | 41.8% (37–47%) | 43.8% | 41.5% |

- **Raw effect is real but small:** three straight wins → 56%, three straight losses → 42%.
- **It is mostly quality, not momentum:** the model (which has `diff_streak` but mostly rates fighters by Elo and skill) and the closing line already expect nearly the same rates. No pattern is off from the model by more than the 95% interval.
- **Walk-forward win model** (log loss 2012+ / 2020+): current 0.6367 / 0.6292. Removing `diff_streak` +0.0005 [−0.0002, +0.0012]; replacing it with last result or net of last 3 UFC results, +0.0005 to +0.0006; adding net of last 3 on top +0.0002; adding net of last 3 pro fights (all promotions) −0.0003 [−0.0017, +0.0010]. None is distinguishable from zero. Nothing shipped; `diff_streak` stays.

**Bookmakers vs time:** the closing line's Brier was 0.20–0.22 through 2022 and 0.198–0.201 since 2024; the model's gap to it has stayed 0.01–0.02 throughout. That fits the flattening of the value-picks profit line since 2023.

## App changes on 2026-11-20 (M11, M12, M13)

| ID | What changed |
|----|--------------|
| M11 | **Fighter names open the Fighter page** everywhere names are listed. Tables use single-cell selection: a name cell opens that fighter (`?fighter=<id>`), any other cell opens the bout. Headings use `st.page_link`. Both stay in the same Streamlit session, so the password isn't asked again (a plain link would start a new session). **Model performance** gained the last three cards and "Betting the model": $100 on every pick vs Kelly-sized by edge (bankroll and fraction adjustable), for the last three cards, this year and all time. |
| M12 | **Bout page:** closing odds as a table; "How the model picks the most likely ending" (win chance × share of that fighter's wins by each method, then the inputs that tilt the method split, from `outcome.method_contributions`); **expected fight stats** (per-round projections × expected rounds, where expected rounds = P(distance) × full length + otherwise the average finished UFC fight of that length); **saved hypotheses** as a table with a so-what line, saying plainly that they don't change the prediction and whether the model already uses each input. |
| M13 | **Suggested bets** on the Bout page: moneyline (feed prices), method of victory, how the fight ends and goes the distance (prices typed in by hand, since the feed has no props). A bet needs an expected return of at least 5%; stakes are quarter Kelly on a 100-unit bankroll, rounded down to quarter units and capped at 3 units; 1 unit = $50 by default. Method and distance markets are skipped while their calibration gate fails. Round betting isn't offered because the model doesn't predict the round of a finish. |

Betting results with a $1,000 bankroll at quarter Kelly (best closing price, so slightly flattering): all fights since 2012, $100 a pick +$33,747 on $710,300 staked (+4.8%) and edge-sized +$17,210 on $342,636 (+5.0%); 2026 so far, roughly break-even and −3.9%. The closing line's Brier score improved from 0.21–0.22 before 2023 to about 0.20 since 2024 while the model's gap to it stayed at 0.01–0.02.

## Peak age and ring rust on 2026-11-20

`scripts/age_layoff_experiment.py`, run on the 2026-11-19 release rebuilt with M9.

**Age curve by division.** Win chance against an opponent aged 29–30 from a logistic regression on age bands (own minus opponent's), UFC bouts 2005+. Age alone:

| Division | <25 | 25-26 | 27-28 | 29-30 | 31-32 | 33-34 | 35-36 | 37+ |
|---|---|---|---|---|---|---|---|---|
| All | 58% | 54% | 54% | 50% | 46% | 43% | 39% | 33% |
| Fly & bantam | 65% | 57% | 57% | 50% | 47% | 42% | 43% | 32% |
| Feather & light | 60% | 54% | 58% | 50% | 45% | 42% | 34% | 31% |
| Welter & middle | 54% | 52% | 49% | 50% | 47% | 44% | 39% | 30% |
| Light heavy & heavy | 56% | 51% | 54% | 50% | 46% | 41% | 42% | 37% |
| Women | 56% | 58% | 55% | 50% | 48% | 46% | 40% | 33% |

With experience, ratings and skills held equal, the curve is the same shape (all divisions: 58% under 25 down to 31% at 37+). **No division peaks at 30–33.** Younger is better throughout, slightly flatter at welter/middle and heavier. Likely reason: a 23-year-old in the UFC is already an elite prospect, and inexperience shows up in the experience and rating inputs, not in age.

**Ring rust**, results vs the model's out-of-sample chance by time since the last UFC fight (2012+):

| Layoff | Fighters | Won | Model expected | Gap |
|---|---|---|---|---|
| <4 months | 2,730 | 50.7% | 51.2% | −0.6 ± 1.7 |
| 4–8 months | 6,243 | 51.9% | 50.5% | +1.4 ± 1.2 |
| 8–12 months | 1,991 | 50.4% | 49.6% | +0.8 ± 2.1 |
| 12–18 months | 829 | 45.1% | 47.7% | −2.6 ± 3.2 |
| 18–24 months | 249 | 36.9% | 47.5% | −10.6 ± 5.8 |
| 2+ years | 225 | 48.9% | 47.9% | +1.0 ± 6.0 |

The 18–24-month dip is the only gap outside its interval, on 249 fighters, and it doesn't continue past 2 years, so it looks like noise or selection (injury layoffs), not a steady rust effect. The bookmakers priced it partly (44.6%).

**Walk-forward win model** (log loss 2012+ / 2020+; current 0.6367 / 0.6292):

| Variant | Change, 2012+ (95% interval) |
|---|---|
| No age input | +0.0110 [+0.0077, +0.0142] |
| Age replaced by distance from 31 | +0.0110 [+0.0077, +0.0142] |
| Age replaced by under-29 and over-33 penalties | +0.0017 [−0.0000, +0.0034] |
| Current + under-29 and over-33 penalties | −0.0000 [−0.0010, +0.0010] |
| Current + log days since last fight | +0.0005 [+0.0001, +0.0009] |
| Current + layoff over 1 year | +0.0003 [−0.0011, +0.0018] |
| Current + layoff over 18 months | −0.0000 [−0.0009, +0.0008] |
| Current + layoff over 1 year × years past 33 | −0.0003 [−0.0011, +0.0006] |

Age matters a lot (removing it costs 0.011), but the straight-line gap is already the best shape. Nothing shipped. Brian Ortega (UFC Fight Night, 2026-11-21) is coming off 455 days out at 35.7; the model counts his age, not the layoff.

## Method model: all-promotion finish shares on 2026-11-20 (M14)

Prompted by Terrance McKinney (19-9 pro, no decision in any fight) being given 28% to win by decision against Jim Miller at UFC 334. Two checks:

- **Reality:** fighters who had never gone the distance in 5+ UFC fights still won by decision 26% of the time (139 fighter-sides, 2012+), so a decision chance isn't absurd. But the method model only saw UFC rates, and McKinney's record outside the UFC (13 more fights, all finishes) was invisible to it.
- **Fix:** per side, the share of pro wins that were finishes and the share of pro losses that were finishes, across every promotion, as of the day before the bout, shrunk towards 78% (the pre-2012 finish share) by 5 fights and given to the method model as log-odds (`self/opp_pro_win_finish_pct`, `self/opp_pro_loss_finish_pct` in `stat_meta.py`; `scripts/method_finish_experiment.py`).

| Method model | Log loss 2012+ | Log loss 2020+ | KO gate | Sub gate | Dec gate |
|---|---|---|---|---|---|
| Before | 1.5985 | 1.5806 | fail | pass | pass |
| + shares as plain rates | 1.5863 | 1.5691 | fail | pass | pass |
| **Shipped:** + shares as log-odds | **1.5858** | **1.5686** | **pass** | pass | pass |

Confirmed by a full rebuild of the 2026-11-19 release: 1.5985 → 1.5860, all gates pass, win model unchanged (0.6367). McKinney vs Miller now reads McKinney KO/TKO 37%, submission 9%, decision 17%, and the fight goes the distance 22% (was 32%). The gain is about 3.5 times the performance rating's.

**App (M14):** the first page is **Fight Cards** (the entry point `Home.py` now lists the pages with `st.navigation`, so the hosted app's main file is unchanged; Previous Cards moved up to second). Card changes are a collapsed expander. The "UFC fights" column is now **Bet opportunity**: 1–5 stars for the better moneyline side's expected return at the best current price, split at the backtest's fifths (5%, 15%, 27%, 50%). Returns by fifth over 2015+ ranged from −1% to +14% with no steady rise, so the stars rank disagreement with the market, not proven value; the help text says so.

## Experiments page on 2026-11-20 (M16)

The app's **Experiments** page lists every model experiment in plain language (idea, what we found, numbers, verdict), with tabs for "Didn't help" and "Shipped". The entries live in `src/fightdb/app/experiments.py`: **add one there whenever an experiment finishes**, alongside the full write-up here.

## Look and speed pass on 2026-11-20 (M17)

Owner brief: much easier to read, "less is more", no decorative AI-style UI (eyebrows, kickers, hero banners, emoji, gradients), and no page may get slower.

- **Shared:** one muted accent colour (blue and orange are reserved for the two fighters), plain sidebar names, dates like "21 Nov 2026", page titles that match the sidebar, one disclaimer line per page (`components.footer`), whole-number percentages in tables (`components.as_pct` + `pct_column`).
- **Bout page order:** fighters → Prediction → Betting (odds, model vs bookmakers, line movement, suggested bets) → Expected fight stats (per round collapsed) → Side by side → How the model got here (all collapsed, Elo included) → Context (hypotheses, common opponents, round stats). Captions cut to one short line each.
- **Experiments:** three numbers, one chart of each measured idea's effect with its 95% range, one line per idea with details collapsed, and an All / Didn't help / Shipped filter. Each `Experiment` now has a `headline` and, where measured, an `effect`.
- **Model Performance:** three headline numbers; input importance and edge-size returns moved into a collapsed "More detail".
- **Speed:** cached scored bouts, card summaries, market prices and betting results; Value Picks summarises cards in one grouped pass. Warm reruns: Previous Cards 0.39 → 0.02 s, Value Picks 0.58 → 0.05 s, Model Performance 0.40 → 0.12 s; every other page within noise (Bout 0.268 s on main vs 0.264 s).

## Recency on 2026-11-20 (M18)

`scripts/recency_experiment.py`, on the 2026-11-19 release rebuilt with M14. Two separate questions.

**1. Training recency (shipped).** Refit each walk-forward year with sample weights halving every H years before the test year. The unweighted run reproduces the current model exactly (0.6367 / 1.5860).

| Weighting | Win log loss change (95% interval) | Method log loss change | KO / sub / dec gates |
|---|---|---|---|
| Win model, 2 years | −0.0005 [−0.0021, +0.0011] | −0.0004 | pass / pass / pass |
| Win model, 4 years | −0.0009 [−0.0019, +0.0001] | −0.0008 | pass / pass / pass |
| **Win model, 8 years (shipped)** | **−0.0007 [−0.0013, −0.0002]** | −0.0007 [−0.0012, −0.0001] | pass / pass / pass |
| Method model, 2 / 4 / 8 years | 0 | +0.0048 / +0.0003 / −0.0007 | 4 years fails KO |
| Both, 8 years | −0.0007 | −0.0013 [−0.0025, −0.0001] | KO fails |

Win-model half-lives of 6, 8, 10 and 12 years all helped (−0.0008 to −0.0006, every interval below zero, on 2020+ alone too), so the choice isn't a lucky pick; 8 is the middle. `outcome.WIN_HALF_LIFE_YEARS = 8`; weights count back from the year after the latest training fight. Full rebuild: win 0.6367 → 0.6360, accuracy 64.0% → 64.1%, method 1.5860 → 1.5854, all gates pass. `feature_importance` still uses unweighted fits (diagnostic only).

**2. Fighter recency (no gain).** Recency-weighted per-minute striking, takedown, knockdown and control rates (half-life 1, 2 or 4 years, shrunk by 15 minutes), as fighter gaps on top of the win model: +0.0008 [−0.0006, +0.0023] and similar; recent-minus-career trends ±0.0001. Dan Hooker's decline is visible (landed 4.82 → 4.50, absorbed 4.94 → 5.42 a minute at a 2-year half-life) but the ratings already carry it.

## Activity on 2026-11-20 (M19, no gain)

`scripts/activity_experiment.py`, on the 2026-11-20 release (M14 + M18). Owner idea: an active fighter (Dan Hooker, 3 fights in the past year, all losses) should get credit over an inactive one (Brian Ortega, 455 days out). Fight days per fighter in the 12, 18 and 24 months before each bout, across all promotions (pro records plus UFC history), wins and losses counted separately. Activity only; fight-wear inputs stay out (AGENTS.md). The walk-forward uses the live recency weights and reproduces the live model (0.6360, 64.1%).

| Fights in prior 24 months | Fighters | Won | Model expected | Bookmakers expected |
|---|---|---|---|---|
| 0 | 198 | 44.9% | 48.2% | 44.7% |
| 1 | 897 | 43.9% | 46.8% | 46.1% |
| 2 | 2,445 | 46.2% | 48.7% | 47.9% |
| 3 | 3,642 | 50.5% | 49.9% | 50.2% |
| 4+ | 6,914 | 52.0% | 51.0% | 51.3% |

| Added to the win model | Log loss change (95% interval) | Accuracy |
|---|---|---|
| Fights, last 12 months | −0.0000 [−0.0005, +0.0004] | 64.1% |
| Fights, last 24 months | −0.0004 [−0.0009, +0.0001] | 64.2% |
| Log fights, last 24 months | −0.0005 [−0.0014, +0.0003] | 64.2% |
| Fought anywhere in last 18 months | +0.0000 [−0.0009, +0.0010] | 64.4% |
| Fights, wins and losses, last 24 months | −0.0007 [−0.0020, +0.0007] | 64.7% |
| Fights in 24 months × years past 33 | +0.0004 [−0.0000, +0.0008] | 64.1% |
| UFC debut flag (comparison, not activity) | −0.0009 [−0.0021, +0.0003] | 64.2% |

The less active do slightly worse than the model expects, but the bookmakers already price it. A first version of the 18-month flag scored −0.0014 [−0.0029, +0.0000] only because UFC debutants (no previous UFC date) counted as inactive; counting all promotions removes it. Hooker vs Ortega moves from 38% to at most 41%. Injuries, withdrawals before 2026 and weight cuts aren't in the data.

## Weight misses on 2026-11-20 (M20)

**Data.** `data/overrides/ufc_weight_misses.csv` (hand-kept, 2018-01-01 through UFC 334; how to update it is in `ufc_weight_misses.md`) is loaded into a `weight_misses` table on every refresh by `pipeline/weight_misses.py`. Each row is linked to the fighter's bout on that card (event within a day; exact name, or a close spelling among that card's fighters only), preferring the completed copy when a card is stored twice, else to the fighter alone when the name is unambiguous. Names no rule can match go under `names:` in `fighter_identity.yaml` (Katlyn Chookagian → Cerminara). Result: 253 of 293 official misses linked to a bout, 36 to the fighter only (mostly cancelled bouts), 4 unlinked (cancelled, never fought in the UFC). The file lists only misses, so no row means "none recorded", and nothing before 2018 is known.

**Experiment.** `scripts/weight_miss_experiment.py`, 2018+ bouts, earlier misses strictly before the bout.

| Fighters | n | Won | Model expected | Closing line expected |
|---|---|---|---|---|
| Missed weight for this fight | 249 | 42.6% | 49.0% | 47.3% |
| 1 earlier miss | 605 | 46.0% | 48.3% | 49.2% |
| 2+ earlier misses | 164 | 41.5% | 48.0% | 47.4% |
| Earlier miss, made weight | 712 | 46.2% | 48.6% | 49.1% |
| Earlier miss, missed again | 57 | 29.8% | 44.3% | 45.2% |

| Back, best closing price | Bets | Return (95% interval) |
|---|---|---|
| Every fighter (baseline) | 8,794 | −3.2% [−5.6%, −0.8%] |
| Opponent of a fighter who missed weight | 249 | +11.6% [−2.7%, +26.6%] |
| Opponent of a past misser who missed again | 57 | +29.8% [+2.2%, +59.6%] |
| Opponent of a past misser who made weight | 704 | +4.9% [−3.8%, +13.2%] |
| Opponent of a 2+ time misser | 163 | +8.2% [−8.0%, +25.2%] |

Win model (2019+): this fight's miss +0.0002 [−0.0011, +0.0015], earlier misses −0.0002 [−0.0016, +0.0013], any earlier miss −0.0002, both −0.0004/+0.0001; no gain. The +11.6% held in both 2018–21 (+14.6%) and 2022–26 (+9.3%) but neither half is significant on its own. The repeat-misser angle is significant only before allowing for five angles tried. A miss is known only after weigh-ins, so it can only matter if the CSV is updated on weigh-in day.

**On screen (M21).** The Bout page's profile table shows each fighter's weigh-in for that bout ("Missed by 4.2 lb", or "No miss recorded" only for cards up to the list's latest card, else "—") and their official misses before it. A one-line note gives the 2018+ result (missers won 43%, closing odds expected 47%) when someone missed or has 2+ earlier misses. The Fighter page has a Weigh-ins list with source links and a Weigh-in column in the fight history. Not a model input.

## Registered, not run: travel and Middle East judging (F8)

Owner idea 2026-11-20. (1) Home advantage and travel: distance from the fighter's home country and fighting at home, against the model's chance. (2) Judging: judges' round scores vs the stat-predicted round winner (`ratings.ROUND_WEIGHTS`) for fighters from Russia, the Caucasus, Central Asia and the Arab world on Middle East cards (about 31 events: Abu Dhabi, Riyadh, Doha, Baku) vs elsewhere. **Blocker:** `fighters.nationality` is almost empty (28 of 2,838); `pro_fighters.nationality` covers about 84,000 of 185,000 but isn't joined to UFC fighter IDs yet (24 matches by ID), so link by the M6 name rules first. Surname endings (-ov/-ev) only as a separately reported fallback. Supersedes F1.

## Registered, not run: damage (F9)

Owner idea 2026-11-20, kept for later. How hurt a fighter has been, as opposed to how often they fight (M19): recent and career strikes and knockdowns absorbed, KO losses, and short turnarounds after a KO loss, against the model and the closing line, then as walk-forward inputs. The `wear_*` snapshot columns already exist. **Blocker:** AGENTS.md excludes evaluating fight-wear features for the model until the owner lifts it.

## Expert picks on the Bout page on 2026-12-10 (M23)

The owner's UFC n8n (homelab) extracts YouTube pickers' picks and summaries of what they said. Its workflow `svc.export_expert_picks` writes one JSON file per event to a **private** GitHub repository every 30 minutes, committing only when something changed. The Bout page shows them in **What the cappers are saying**: how many pickers take each fighter, then one expandable block per picker with the pick, confidence (1–10), the reasons, what they said about each fighter, how they see the fight going, other tips, and a link to the video. Once a card is graded, each block shows whether the pick was right.

- Owner only: hidden from visitors when `APP_PASSWORD` is set, and hidden everywhere until `EXPERT_PICKS_REPO` and `EXPERT_PICKS_TOKEN` (or `EXPERT_PICKS_DIR`) are set. The summaries never enter the public database release.
- Matching: event files within two days of the bout's date, then the bout by fighter names (`identity.same_matchup`). Fighter contexts follow the page's fighter order.
- Format: `src/fightdb/sources/expert_picks.py` (schema_version 1). Read through the GitHub API with a fine-grained, read-only token, cached for 10 minutes.
- Next: rate each channel on earlier cards only, then test a "model + experts" layer out of sample before showing any blended number.

## Decision models on 2026-12-10 (M25)

Follows the [fight-decisions-lab](https://github.com/kevinofsydney/fight-decisions-lab) backtest, which used this database read-only. Three decision models on OpenRouter (`POST /api/alpha/decisions`) are asked who wins (A or B), how (six endings) and when (round or decision), each in three ways: `anon` (pre-fight stats only, fighters labelled A and B), `named` (the same plus names and the event date) and `names_only` (names, date and division). Which fighter is shown as A is a deterministic per-bout coin flip (the listed-first fighter wins 77% of pre-2012 bouts). Fight-wear stats, `last_ko_loss` and `last_five_round_war` are never sent (AGENTS.md).

- **Files owned:** `src/fightdb/decisions/**`, `src/fightdb/app/decision_models_view.py`, the `decision_predictions` table in `src/fightdb/db/schema.sql`, `openrouter_decision` in `src/fightdb/sources/http.py`, the `decisions` commands in `cli.py`, the decision step in `pipeline/refresh.py`, the section hooks in `app/pages/1_Bout.py` and `app/pages/4_Model_Performance.py`, `OPENROUTER_API_KEY` / `DECISIONS_REFRESH_BUDGET` in `config.py` and `.env.example`, and their tests (`tests/decisions/`, `tests/fixtures/openrouter/`).
- **Storage:** `decision_predictions`, one row per bout, model and variant: the model's own probabilities (normalised; a refusal stores `p_a` NULL), fighter IDs as shown, the market and our model's chance when asked, `usage.cost`, the served model version, origin and time. Kept across refreshes.
- **Upcoming:** when `OPENROUTER_API_KEY` is set, the daily refresh asks about every scheduled bout in the next 14 days not asked yet, capped at `DECISIONS_REFRESH_BUDGET` (default $0.25; a 13-bout card is about $0.012). Failures only add a warning. The GitHub Actions refresh doesn't pass the key, so it asks nothing there. By hand: `fightdb decisions predict`.
- **Historical:** opt-in only, never in CI: `fightdb decisions backfill --budget 1 --from 2018-01-01 [--model ...] [--variant ...] [--limit N]`. It prints the estimate and asks before spending; the cap counts the exact `usage.cost`. All history is about 7,000 bouts x 9, roughly $8. The lab's paid answers load for free: `fightdb decisions import ../fight-decisions-lab/runs/*.jsonl ../fight-decisions-lab/forward/*/predictions.jsonl` (22,132 answers).
- **Shown:** Bout page, "What the decision models say": each model's pick and chance per variant and its most likely ending. Probabilities are corrected with the lab's temperatures (one per model and question, fitted on 200 2008-2011 bouts). Answers given after the fight carry a warning that the named columns measure memory. Model Performance and `fightdb decisions eval`: accuracy, log loss and AUC per model, variant and timing (before the fight / after it, 2012+ / after it, 2008-2011), with the closing line and our win model on the same bouts.
- **Results so far** (lab answers, stats only, 6,942 bouts 2012+): Jev 59.7%, Gemini 60.4%, GPT-6 Luna 60.5% of winners; closing line 66.9%, our model 64.2%. Log loss 0.663-0.673 corrected vs 0.605 (closing line) and 0.635 (ours). With names only, Jev picked 75.1% of 2008-2011 winners (closing line 72.6%): memory. Only bouts asked before the fight test the named variants.
