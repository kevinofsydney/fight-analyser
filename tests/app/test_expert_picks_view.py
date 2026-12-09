from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from fightdb.app import expert_picks_view
from fightdb.config import get_settings

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "expert_picks"


@pytest.fixture
def picks_dir(monkeypatch):
    monkeypatch.setenv("EXPERT_PICKS_DIR", str(FIXTURES))
    monkeypatch.setenv("APP_PASSWORD", "")
    get_settings.cache_clear()
    expert_picks_view._event_files.clear()
    yield
    get_settings.cache_clear()
    expert_picks_view._event_files.clear()


def test_not_configured_by_default(monkeypatch):
    for key in ("EXPERT_PICKS_DIR", "EXPERT_PICKS_REPO", "EXPERT_PICKS_TOKEN"):
        monkeypatch.setenv(key, "")
    get_settings.cache_clear()
    assert not expert_picks_view.configured()
    get_settings.cache_clear()


def test_loads_takes_from_a_local_folder(picks_dir):
    takes = expert_picks_view.load_takes("Adam Alpha", "Bruno Beta", date(2030, 3, 1))
    assert takes is not None and len(takes.pickers) == 3


def _section():
    from datetime import date as d

    from fightdb.app import expert_picks_view as view

    view.render("Bruno Beta", "Adam Alpha", d(2030, 3, 1))


def test_section_shows_tally_and_each_picker(picks_dir):
    at = AppTest.from_function(_section).run()
    assert not at.exception
    assert at.subheader[0].value == "What the cappers are saying"
    assert "1 of 2 pickers take **Bruno Beta**" in at.markdown[0].value
    labels = [e.label for e in at.expander]
    assert labels[0] == "Picker One · picks Adam Alpha · confidence 8/10 · ✅ right"
    assert labels[2] == "Picker Three · no pick"
    texts = " ".join(m.value for m in at.markdown)
    assert "**On Bruno Beta:** Beta hits hard" in texts
    assert r"costs \$5" in texts


def test_section_hidden_for_visitors_when_a_password_is_set(picks_dir, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "secret")
    get_settings.cache_clear()
    at = AppTest.from_function(_section).run()
    assert not at.exception
    assert not at.subheader
