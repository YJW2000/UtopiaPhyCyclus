from threading import Event
from time import monotonic, sleep

import pytest

from services import desktop_model_catalog as catalogs
from services.desktop_model import requested_model


def test_picker_returns_fast_agents_while_another_is_starting(monkeypatch):
    release = Event()
    calls = []
    agents = [{'id': name, 'installed': True, 'path': name} for name in ('codex', 'claude')]
    monkeypatch.setattr(catalogs, 'agent_status', lambda _: agents)
    monkeypatch.setattr(catalogs, 'fresh_tool_path', lambda: '')

    def discover(agent, *_):
        calls.append(agent)
        if agent == 'claude':
            assert release.wait(5)
            raise RuntimeError('Signed out')
        return [{'id': 'vision', 'name': 'Vision'}]

    monkeypatch.setattr(catalogs, '_discover', discover)
    catalog = catalogs.DesktopModelCatalog()

    def until(predicate):
        deadline = monotonic() + 4
        while monotonic() < deadline:
            state = catalog.snapshot({})
            if predicate(state):
                return state
            sleep(.01)
        pytest.fail('Model discovery did not finish')

    try:
        partial = until(lambda state: 'codex' in state['catalog'])
        assert partial['pending'] == ['claude']
        release.set()
        complete = until(lambda state: not state['pending'])
        assert complete['catalog'] == {'codex': [{'id': 'vision', 'name': 'Vision'}], 'claude': []}
        assert sorted(calls) == ['claude', 'codex']
        agents.pop()
        refreshed = catalog.snapshot({'refresh': True})
        assert refreshed['pending'] == ['codex'] and 'claude' not in refreshed['catalog']
    finally:
        release.set()
        catalog.close()


def test_native_model_identifiers_round_trip():
    pair = '["deepseek-official","deepseek-v4-flash"]'
    assert requested_model(pair, 'deepseek') == pair
    assert requested_model('opus[1m]', 'claude') == 'opus[1m]'
    with pytest.raises(ValueError):
        requested_model(pair, 'codex')
    with pytest.raises(ValueError):
        requested_model('["x","--flag"]', 'deepseek')
