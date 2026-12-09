"""Expert picks: YouTube pickers' picks and what they said, exported by the owner's n8n.

One JSON file per event (schema_version 1) lives in a private GitHub repository, written by the
UFC n8n workflow `svc.export_expert_picks`. Files are named `<YYYY-MM-DD>_<event_key>.json`
with the event's UTC start date. This module parses them and matches a bout by fighter names.
"""

from __future__ import annotations

import re
from datetime import date, datetime

from pydantic import BaseModel, Field

from fightdb.sources.identity import name_key, normalise_name, same_matchup

SCHEMA_VERSION = 1
_FILE_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})_[A-Za-z0-9_-]+\.json$")


class ExpertProp(BaseModel):
    market: str | None = None
    selection: str | None = None
    fighter: str | None = None
    method: str | None = None
    round: str | None = None
    recommendation_strength: str | None = None


class PickerTake(BaseModel):
    channel_name: str
    video_url: str | None = None
    video_title: str | None = None
    picked_fighter: str | None = None
    confidence_label: str | None = None
    confidence_score: float | None = None
    props: list[ExpertProp] = Field(default_factory=list)
    reasoning_summary: str | None = None
    fighter_a_context: str | None = None
    fighter_b_context: str | None = None
    fight_outlook: str | None = None
    grade: str | None = None


class ExpertBout(BaseModel):
    fight_order: int | None = None
    fighter_a: str
    fighter_b: str
    weight_class: str | None = None
    on_card: bool = True
    pickers: list[PickerTake] = Field(default_factory=list)


class ExpertEvent(BaseModel):
    schema_version: int
    event_key: str
    event_name: str
    event_start_utc: datetime
    bouts: list[ExpertBout] = Field(default_factory=list)


class BoutTakes(BaseModel):
    """One bout's takes, oriented to the caller's fighter order (`fighter_a` is the caller's A)."""

    event_name: str
    fighter_a: str
    fighter_b: str
    pickers: list[PickerTake]


def parse_event(data: object) -> ExpertEvent:
    event = ExpertEvent.model_validate(data)
    if event.schema_version != SCHEMA_VERSION:
        raise ValueError(f"Unsupported expert picks schema_version {event.schema_version}")
    return event


def file_date(name: str) -> date | None:
    m = _FILE_NAME.match(name)
    return date.fromisoformat(m.group(1)) if m else None


def files_near(names: list[str], day: date, days: int = 2) -> list[str]:
    """Event files whose start date is within `days` of `day` (UTC dates can differ by one)."""
    out = []
    for name in names:
        d = file_date(name)
        if d is not None and abs((d - day).days) <= days:
            out.append(name)
    return sorted(out)


def _same_fighter(x: str, y: str) -> bool:
    if name_key(x) == name_key(y):
        return True
    sx, sy = normalise_name(x).split()[-1:], normalise_name(y).split()[-1:]
    return bool(sx) and sx == sy and len(sx[0]) >= 3


def find_bout(events: list[ExpertEvent], fighter_a: str, fighter_b: str) -> BoutTakes | None:
    """The takes for this matchup, with fighter contexts and order following the caller's A/B."""
    for event in events:
        for bout in event.bouts:
            if not same_matchup(bout.fighter_a, bout.fighter_b, fighter_a, fighter_b):
                continue
            swapped = _same_fighter(bout.fighter_a, fighter_b) and not _same_fighter(
                bout.fighter_a, fighter_a
            )
            pickers = [
                p.model_copy(
                    update={
                        "fighter_a_context": p.fighter_b_context,
                        "fighter_b_context": p.fighter_a_context,
                    }
                )
                if swapped
                else p
                for p in bout.pickers
            ]
            return BoutTakes(
                event_name=event.event_name,
                fighter_a=fighter_a,
                fighter_b=fighter_b,
                pickers=pickers,
            )
    return None


def tally(takes: BoutTakes) -> dict[str, int]:
    """Pickers per side ("a", "b") and those who discussed the bout without a pick ("none")."""
    counts = {"a": 0, "b": 0, "none": 0}
    for p in takes.pickers:
        if not p.picked_fighter:
            counts["none"] += 1
        elif _same_fighter(p.picked_fighter, takes.fighter_a):
            counts["a"] += 1
        elif _same_fighter(p.picked_fighter, takes.fighter_b):
            counts["b"] += 1
        else:
            counts["none"] += 1
    return counts
