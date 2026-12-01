"""Read selectable models from the same local CLIs that run desktop jobs."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from services.local_agent import _agent_environment, _events
from services.local_process import run


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}


def _output(command, directory, env, payload=None, *, timeout=8):
    try:
        result = run(command, cwd=directory, env=env, input=payload, capture_output=True, timeout=timeout,
                     kill_tree_on_timeout=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired):
        return b''
    return result.stdout if result.returncode == 0 else b''


def _codex(executable, directory, env):
    output = _output([executable, 'debug', 'models'], directory, env)
    try:
        catalog = json.loads(output)
    except ValueError:
        # Older CLI releases have the same model metadata in their local cache.
        folder = Path(env.get('CODEX_HOME') or Path.home() / '.codex')
        catalog = _read_json(folder / 'models_cache.json')
    rows = []
    for model in catalog.get('models', []) if isinstance(catalog, dict) else []:
        if not isinstance(model, dict) or model.get('visibility', 'list') != 'list':
            continue
        model_id = model.get('slug')
        if not isinstance(model_id, str) or not model_id:
            continue
        row = {'id': model_id, 'name': model.get('display_name') or model_id}
        if isinstance(model.get('input_modalities'), list):
            row['images'] = 'image' in model['input_modalities']
        rows.append(row)
    return rows


def _claude(executable, directory, env):
    native = Path(executable).parent / 'node_modules/@anthropic-ai/claude-code/bin/claude.exe'
    if str(executable).lower().endswith('.cmd') and native.is_file():
        executable = str(native)
    command = [executable, '--print', '--input-format', 'stream-json', '--output-format', 'stream-json',
               '--verbose', '--tools', '', '--strict-mcp-config', '--safe-mode', '--no-session-persistence']
    # The SDK initialize handshake reports the account's /model choices without sending a prompt.
    payload = b'{"type":"control_request","request_id":"catalog","request":{"subtype":"initialize"}}\n'
    for event in _events(_output(command, directory, env, payload, timeout=35)):
        if event.get('type') != 'control_response':
            continue
        response = event.get('response') or {}
        if response.get('request_id') != 'catalog' or not isinstance(response.get('response'), dict):
            continue
        models = response['response'].get('models') or []
        rows = []
        for model in models:
            if not isinstance(model, dict):
                continue
            model_id = model.get('value')
            if isinstance(model_id, str) and model_id and model_id != 'default':
                name = model.get('displayName') or model_id
                rows.append({'id': model_id, 'name': name})
        return rows
    return []


def _codebuddy(executable, directory, env):
    from services.other_agent_models import discover_other_models

    rows = discover_other_models('codebuddy', executable, env['PATH'])
    if rows:
        return rows
    # Some versions support --model but omit the model option in ACP session/new.
    help_text = _output([executable, '--help'], directory, env).decode('utf-8', 'replace')
    choices = re.search(r'--model <model>[^\n]*?Currently supported:\s*\(([^)]+)\)', help_text, re.I)
    return [{'id': value.strip(), 'name': value.strip()} for value in choices[1].split(',')] if choices else []


def discover_primary_models(provider, executable, tool_path):
    adapter = {'codex': _codex, 'claude': _claude, 'codebuddy': _codebuddy}.get(provider)
    if not adapter or not executable:
        return []
    with TemporaryDirectory(prefix=f'utopia-models-{provider}-') as directory:
        return adapter(executable, directory, _agent_environment(tool_path))
