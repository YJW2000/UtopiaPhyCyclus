import json

from services import agent_model_sources as sources
from services.codebuddy_agent import codebuddy_acp_command


def test_older_codex_uses_its_own_cache_and_respects_visibility(tmp_path, monkeypatch):
    (tmp_path / 'models_cache.json').write_text(json.dumps({'models': [
        {'slug': 'vision', 'display_name': 'Vision', 'visibility': 'list', 'input_modalities': ['text', 'image']},
        {'slug': 'text', 'visibility': 'list', 'input_modalities': ['text']},
        {'slug': 'internal', 'visibility': 'hide'},
    ]}), encoding='utf-8')
    monkeypatch.setattr(sources, '_output', lambda *args: b'')
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))
    assert sources.discover_primary_models('codex', 'codex', '') == [
        {'id': 'vision', 'name': 'Vision', 'images': True},
        {'id': 'text', 'name': 'text', 'images': False},
    ]


def test_claude_reads_only_model_choices_from_initialize(monkeypatch):
    def output(command, directory, env, payload, **kwargs):
        assert json.loads(payload)['request'] == {'subtype': 'initialize'}
        assert '--safe-mode' in command
        return json.dumps({'type': 'control_response', 'response': {
            'request_id': 'catalog', 'response': {'models': [
                {'value': 'default', 'displayName': 'Default'},
                {'value': 'custom', 'displayName': 'Model', 'description': 'other metadata'},
            ], 'account': {'email': 'private'}},
        }}).encode()

    monkeypatch.setattr(sources, '_output', output)
    assert sources.discover_primary_models('claude', 'claude', '') == [{'id': 'custom', 'name': 'Model'}]


def test_codebuddy_managed_launcher_uses_sibling_installation(tmp_path, monkeypatch):
    launchers = tmp_path / 'launchers'
    launchers.mkdir()
    entry = tmp_path / 'codebuddy/node_modules/@tencent-ai/codebuddy-code/dist/codebuddy-headless.js'
    entry.parent.mkdir(parents=True)
    entry.touch()
    monkeypatch.setattr('services.codebuddy_agent.shutil.which', lambda *args, **kwargs: 'node.exe')
    command = codebuddy_acp_command(str(launchers / 'codebuddy.cmd'), tmp_path, {'PATH': ''})
    assert command[:3] == ['node.exe', str(entry), '--acp']
