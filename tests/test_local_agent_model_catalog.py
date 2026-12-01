import io
import json
from types import SimpleNamespace

from services import local_agent_acp, local_agent_pi
from services import other_agent_models


def test_acp_lists_both_model_formats_without_a_prompt_or_model_change():
    session = {
        'sessionId': 'session',
        'models': {'availableModels': [
            {'modelId': 'one', 'name': 'Model 1', '_meta': {'supportsImages': False}},
            {'modelId': 'legacy', 'name': 'Legacy'},
        ]},
        'configOptions': [{'id': 'model', 'currentValue': 'current', 'options': [
            {'group': 'group', 'options': [{'value': 'one', 'name': 'First'}, {'value': 'new'}]},
        ]}],
    }
    responses = [{'id': 1, 'result': {'protocolVersion': 1, 'agentCapabilities': {
        'promptCapabilities': {'image': True}}}}, {'id': 2, 'result': session}]
    process = SimpleNamespace(stdout=io.BytesIO(''.join(json.dumps(r) + '\n' for r in responses).encode()),
                              stdin=io.BytesIO())
    models = local_agent_acp._conversation(process, [], 'qwen', list_models=True)
    assert json.loads(models) == [
        {'id': 'one', 'name': 'First', 'images': False}, {'id': 'legacy', 'name': 'Legacy'},
        {'id': 'new', 'name': 'new'}, {'id': 'current', 'name': 'current'},
    ]
    assert [json.loads(line)['method'] for line in process.stdin.getvalue().splitlines()] == [
        'initialize', 'session/new',
    ]
    calls = []
    local_agent_acp._select_model(lambda _, method, params: calls.append(method), session, 'qwen', 'legacy')
    assert calls == ['session/set_model']


def test_pi_model_ids_include_the_provider_and_preserve_input_capabilities():
    response = {'type': 'response', 'id': 'catalog', 'success': True, 'data': {'models': [
        {'provider': 'a', 'id': 'shared', 'name': 'First', 'input': ['text']},
        {'provider': 'b', 'id': 'shared', 'input': ['text', 'image']},
    ]}}
    process = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(json.dumps(response).encode()))
    assert json.loads(local_agent_pi._list_models(process)) == [
        {'id': 'a/shared', 'name': 'First', 'images': False}, {'id': 'b/shared', 'name': 'shared', 'images': True},
    ]
    assert json.loads(process.stdin.getvalue())['type'] == 'get_available_models'


def test_qoder_timeout_cache_is_short_lived_and_scoped_to_sign_in(tmp_path, monkeypatch):
    monkeypatch.setenv('UTOPIA_DESKTOP_STATE', str(tmp_path))
    monkeypatch.setenv('QODER_CONFIG_DIR', str(tmp_path))
    (tmp_path / '.auth').mkdir()
    (tmp_path / '.auth/user').touch()
    (tmp_path / '.models').mkdir()
    marker = tmp_path / '.models/default'
    marker.write_text('{"uid":"first-user"}')
    launcher = tmp_path / 'qoder'
    launcher.touch()
    key = other_agent_models._qoder_cache_key(launcher)
    rows = [{'id': 'server-model', 'name': 'First'}]
    other_agent_models._qoder_cached_models(key, rows)
    assert other_agent_models._qoder_cached_models(key) == rows
    assert 'first-user' not in (tmp_path / 'qoder-models.json').read_text()
    marker.write_text('{"uid":"second-user"}')
    assert other_agent_models._qoder_cached_models(other_agent_models._qoder_cache_key(launcher)) == []
    now = other_agent_models.time()
    monkeypatch.setattr(other_agent_models, 'time', lambda: now + 901)
    assert other_agent_models._qoder_cached_models(key) == []
