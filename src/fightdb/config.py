"""Runtime settings, read from environment variables and `.env` (see `.env.example`)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

FIGHT_CANON_REPO = "Jadevit/fight-canon-db"
FIGHT_CANON_ASSET = "canon.db"
GRECO_RAW_BASE = "https://raw.githubusercontent.com/Greco1899/scrape_ufc_stats/main"
GRECO_FILES = (
    "ufc_event_details.csv",
    "ufc_fight_details.csv",
    "ufc_fight_results.csv",
    "ufc_fight_stats.csv",
    "ufc_fighter_details.csv",
    "ufc_fighter_tott.csv",
)
ESPN_SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/mma/ufc/scoreboard"
OPENROUTER_DECISIONS_URL = "https://openrouter.ai/api/alpha/decisions"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    db_path: Path = Path("data/fightdb.duckdb")
    download_dir: Path = Path("data/sources")
    log_dir: Path = Path("data/logs")
    overrides_dir: Path = Path("data/overrides")
    hypotheses_dir: Path = Path("hypotheses")
    # The owner's own picks (My picks page). Separate from the database, which is replaced daily.
    picks_path: Path = Path("data/picks.sqlite")

    odds_api_key: str = ""
    # Decision-model predictions (fightdb.decisions). Blank: the daily refresh skips them.
    openrouter_api_key: str = ""
    # USD cap on decision-model requests per refresh run (upcoming cards only).
    decisions_refresh_budget: float = 0.25

    history_source: Literal["fight_canon", "greco"] = "fight_canon"
    history_stale_days: int = 7
    # Data-quality gate (pipeline/quality.py); measured 2026-11-09: 5.5% NULL reach, 100% coverage.
    dq_max_null_reach: float = 0.15
    dq_min_stats_coverage: float = 0.95
    http_user_agent: str = "fight-analyser/0.1 (+https://github.com/kevinofsydney/fight-analyser)"

    refresh_cron: str = "0 11 * * *"

    units: Literal["metric", "imperial", "both"] = "both"
    stale_after_hours: int = 36
    db_max_age_hours: int = 12
    data_release_url: str = ""

    app_password: str = ""
    # Expert picks (owner only): files exported by the owner's n8n to a private GitHub repo.
    # Set the repo ("owner/name") and a read-only fine-grained token, or a local copy's folder.
    expert_picks_repo: str = ""
    expert_picks_token: str = ""
    expert_picks_dir: Path | None = None

    @field_validator("expert_picks_dir", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        return None if value == "" else value

    discord_webhook_url: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
