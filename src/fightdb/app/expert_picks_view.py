"""Bout page section "What the cappers are saying": expert picks and what each picker said.

Owner only. The summaries come from a private repository and are not shown to visitors.
"""

from __future__ import annotations

import json
import logging
from datetime import date
from typing import Any

import streamlit as st

from fightdb.config import get_settings
from fightdb.sources import expert_picks, http

log = logging.getLogger(__name__)
TTL = 600
_GRADES = {"CORRECT": "✅ right", "INCORRECT": "❌ wrong"}


def configured() -> bool:
    s = get_settings()
    return s.expert_picks_dir is not None or bool(s.expert_picks_repo and s.expert_picks_token)


def _is_owner() -> bool:
    return not get_settings().app_password or bool(st.session_state.get("auth_ok"))


@st.cache_data(ttl=TTL, show_spinner=False)
def _event_files(day: date) -> list[dict[str, Any]]:
    """Raw event files starting within two days of `day`, from the local folder or GitHub."""
    s = get_settings()
    if s.expert_picks_dir is not None:
        folder = s.expert_picks_dir / "events"
        if not folder.is_dir():
            return []
        names = expert_picks.files_near([p.name for p in folder.glob("*.json")], day)
        return [json.loads((folder / n).read_text(encoding="utf-8")) for n in names]
    with http.make_client(timeout=20.0) as client:
        names = http.github_dir_names(client, s.expert_picks_repo, "events", s.expert_picks_token)
        return [
            http.github_file_json(client, s.expert_picks_repo, f"events/{n}", s.expert_picks_token)
            for n in expert_picks.files_near(names, day)
        ]


def load_takes(fighter_a: str, fighter_b: str, event_date: date) -> expert_picks.BoutTakes | None:
    events = [expert_picks.parse_event(raw) for raw in _event_files(event_date)]
    return expert_picks.find_bout(events, fighter_a, fighter_b)


def _md(text: str | None) -> str:
    # Model-written text: keep "$" from starting LaTeX and "~" from striking through.
    return (text or "").replace("$", r"\$").replace("~", r"\~")


def _headline(p: expert_picks.PickerTake) -> str:
    parts = [p.channel_name, f"picks {p.picked_fighter}" if p.picked_fighter else "no pick"]
    if p.picked_fighter and p.confidence_score is not None:
        parts.append(f"confidence {p.confidence_score:.0f}/10")
    if p.grade in _GRADES:
        parts.append(_GRADES[p.grade])
    return " · ".join(parts)


def render(fighter_a: str, fighter_b: str, event_date: date) -> None:
    """Draw the section, or nothing when not configured, not the owner, or no picks match."""
    if not configured() or not _is_owner():
        return
    try:
        takes = load_takes(fighter_a, fighter_b, event_date)
    except Exception:
        log.warning("Expert picks could not be loaded", exc_info=True)
        st.subheader("What the cappers are saying")
        st.caption("Expert picks couldn't be loaded right now.")
        return
    if takes is None or not takes.pickers:
        return

    st.subheader("What the cappers are saying")
    n = expert_picks.tally(takes)
    picked = n["a"] + n["b"]
    line = f"{n['a']} of {picked} pickers take **{fighter_a}**, {n['b']} take **{fighter_b}**."
    if n["none"]:
        line += f" {n['none']} more discussed the bout without a pick."
    st.markdown(line)
    st.caption(
        "Summaries of what each YouTube picker said, written by a language model from the video "
        "transcript. Check the video before relying on a detail."
    )
    for p in takes.pickers:
        with st.expander(_headline(p)):
            if p.picked_fighter and p.reasoning_summary:
                st.markdown(f"**Why {_md(p.picked_fighter)}:** {_md(p.reasoning_summary)}")
            if p.fighter_a_context:
                st.markdown(f"**On {_md(fighter_a)}:** {_md(p.fighter_a_context)}")
            if p.fighter_b_context:
                st.markdown(f"**On {_md(fighter_b)}:** {_md(p.fighter_b_context)}")
            if p.fight_outlook:
                st.markdown(f"**How they see it going:** {_md(p.fight_outlook)}")
            props = [x.selection for x in p.props if x.selection]
            if props:
                st.markdown("**Also tipped:** " + "; ".join(_md(x) for x in props))
            if p.video_url:
                st.markdown(f"[Watch: {_md(p.video_title or 'the video')}]({p.video_url})")
