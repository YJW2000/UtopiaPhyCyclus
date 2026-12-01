"""Discover models using the same account and launcher as desktop Agent requests."""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import time

from services.local_agent import AgentResponseError, _acp_command, _acp_worker, _agent_environment


def _glm_models():
    import requests
    from services.local_agent_glm import _credentials

    credentials = _credentials()
    if not credentials:
        return []
    endpoint, key = credentials
    # The adapter accepts chat completions, while the API also serves image,
    # embedding and audio models.
    models = {}
    try:
        response = requests.get(endpoint.removesuffix('/chat/completions') + '/models',
                                headers={'Authorization': f'Bearer {key}'}, timeout=(3, 5), allow_redirects=False)
        if response.ok:
            for model in response.json().get('data') or []:
                model_id = model.get('id') if isinstance(model, dict) else None
                if (isinstance(model_id, str) and model_id.lower().startswith('glm-')
                        and not any(part in model_id.lower() for part in ('-image', '-tts', '-asr', '-voice'))):
                    models[model_id] = {'id': model_id, 'name': model_id, 'images': False}
    except (requests.RequestException, AttributeError, TypeError, ValueError):
        pass
    return list(models.values()) or [{'id': 'glm-5.3', 'name': 'GLM-5.3', 'images': False}]


def _qoder_cache_key(executable):
    # Bound a short-lived fallback to this launcher's sign-in. The credential
    # file is opaque: its metadata is enough to invalidate on login or logout.
    if not os.environ.get('UTOPIA_DESKTOP_STATE'):
        return None
    root = Path(os.environ.get('QODER_CONFIG_DIR') or Path.home() / '.qoder')
    try:
        auth = (root / '.auth/user').stat()
        marker = json.loads((root / '.models/default').read_text(encoding='utf-8'))
        uid = marker['uid']
        if isinstance(uid, str) and uid:
            signature = [str(executable), Path(executable).stat().st_mtime_ns, str(root), uid,
                         auth.st_mtime_ns, auth.st_size]
            return sha256(json.dumps(signature).encode()).hexdigest()
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return None


def _qoder_cached_models(key, models=None):
    from services.file_service import atomic_write_text
    if not key:
        return []
    cache = Path(os.environ['UTOPIA_DESKTOP_STATE']) / 'qoder-models.json'
    try:
        if models is None:
            saved = json.loads(cache.read_text(encoding='utf-8'))
            if saved.get('key') == key and 0 <= time() - saved['time'] < 900 and isinstance(saved['models'], list):
                return saved['models']
        else:
            atomic_write_text(str(cache), json.dumps({'key': key, 'time': time(), 'models': models}, ensure_ascii=False))
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        pass
    return []


def discover_other_models(provider, executable, tool_path):
    """Return a catalog without sending a prompt or switching the user's model."""
    if provider == 'glm':
        return _glm_models()
    if not executable:
        return []
    env = _agent_environment(tool_path)
    workbuddy_windows = provider == 'workbuddy' and os.name == 'nt'
    qoder_key = _qoder_cache_key(executable) if provider == 'qoder' else None
    try:
        with TemporaryDirectory(prefix=f'utopia-{provider}-models-', ignore_cleanup_errors=workbuddy_windows) as temp:
            directory = Path(temp)
            if provider == 'pi':
                from services.local_agent_pi import pi_worker
                result = pi_worker(executable, directory, env, 20, listModels=True)
            else:
                try:
                    command = _acp_command(provider, executable, directory, env, 15)
                    startup_timeout = 55 if provider == 'qoder' else 30
                    result = _acp_worker(provider, command, directory, env, startup_timeout + 5,
                                         listModels=True, startupTimeout=startup_timeout)
                finally:
                    if workbuddy_windows:
                        from services.local_agent_workbuddy import cleanup_workbuddy_directory
                        cleanup_workbuddy_directory(directory)
            rows = json.loads(result)
            if qoder_key and qoder_key == _qoder_cache_key(executable):
                _qoder_cached_models(qoder_key, rows)
            return rows
    except (AgentResponseError, subprocess.TimeoutExpired) as error:
        timed_out = isinstance(error, subprocess.TimeoutExpired) or b'ACP startup timed out' in error.args[0]
        if timed_out and qoder_key and qoder_key == _qoder_cache_key(executable):
            return _qoder_cached_models(qoder_key)
        return []
    except (OSError, ValueError):
        return []
