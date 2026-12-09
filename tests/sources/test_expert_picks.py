import json
from datetime import date
from pathlib import Path

import pytest

from fightdb.sources import expert_picks

FILE = (
    Path(__file__).resolve().parents[1]
    / "fixtures"
    / "expert_picks"
    / "events"
    / ("2030-03-02_ufc-test-alpha-vs-beta.json")
)


def _event() -> expert_picks.ExpertEvent:
    return expert_picks.parse_event(json.loads(FILE.read_text(encoding="utf-8")))


def test_parse_reads_bouts_and_pickers():
    event = _event()
    assert event.event_name == "UFC Test: Alpha vs. Beta"
    assert [p.channel_name for p in event.bouts[0].pickers] == [
        "Picker One",
        "Picker Two",
        "Picker Three",
    ]
    assert event.bouts[0].pickers[0].props[0].selection == "Adam Alpha by decision"


def test_unknown_schema_version_is_refused():
    raw = json.loads(FILE.read_text(encoding="utf-8")) | {"schema_version": 2}
    with pytest.raises(ValueError, match="schema_version"):
        expert_picks.parse_event(raw)


def test_files_near_uses_the_date_in_the_name():
    names = ["2030-03-02_a.json", "2030-03-05_b.json", "README.md", "2030-02-28_c.json"]
    assert expert_picks.files_near(names, date(2030, 3, 1)) == [
        "2030-02-28_c.json",
        "2030-03-02_a.json",
    ]


def test_find_bout_in_the_same_order():
    takes = expert_picks.find_bout([_event()], "Adam Alpha", "Bruno Beta")
    assert takes is not None
    assert takes.pickers[0].fighter_a_context == "Alpha is the stronger wrestler."


def test_find_bout_reversed_swaps_the_fighter_contexts():
    takes = expert_picks.find_bout([_event()], "Bruno Beta", "Adam Alpha")
    assert takes is not None
    first = takes.pickers[0]
    assert first.fighter_a_context == "Beta hits hard but gets taken down."
    assert first.fighter_b_context == "Alpha is the stronger wrestler."


def test_find_bout_returns_none_for_another_matchup():
    assert expert_picks.find_bout([_event()], "Adam Alpha", "Carl Gamma") is None


def test_tally_counts_each_side_and_no_pick():
    takes = expert_picks.find_bout([_event()], "Bruno Beta", "Adam Alpha")
    assert takes is not None
    assert expert_picks.tally(takes) == {"a": 1, "b": 1, "none": 1}
