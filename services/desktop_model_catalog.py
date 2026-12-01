"""Discover the models offered by installed native Agents without blocking desktop jobs."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic

from services.desktop_model import requested_model
from services.desktop_tool_paths import fresh_tool_path
from services.local_agent import agent_status
from services.local_process import cancellable


def _discover(agent, executable, tool_path):
    if agent in ('codex', 'claude', 'codebuddy'):
        from services.agent_model_sources import discover_primary_models
        rows = discover_primary_models(agent, executable, tool_path)
    else:
        from services.other_agent_models import discover_other_models
        rows = discover_other_models(agent, executable, tool_path)

    models = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            model_id = requested_model(row.get('id'), agent)
        except ValueError:
            continue
        if not model_id:
            continue
        name = row.get('name')
        entry = {'id': model_id, 'name': name.strip()[:200] if isinstance(name, str) and name.strip() else model_id}
        if isinstance(row.get('images'), bool):
            entry['images'] = row['images']
        models[model_id] = entry
    return list(models.values())


class DesktopModelCatalog:
    """The serial desktop RPC reads snapshots while a bounded pool queries individual CLIs."""

    def __init__(self):
        self._workers = ThreadPoolExecutor(max_workers=4, thread_name_prefix='utopia-models')
        self._stopped = Event()
        self._pending = {}
        self._catalog = {}
        self._expires = 0

    def _read(self, agent, tool_path):
        with cancellable(self._stopped):
            return _discover(agent['id'], agent['path'], tool_path)

    def snapshot(self, params):
        for agent, future in list(self._pending.items()):
            if future.done():
                try:
                    self._catalog[agent] = future.result()
                except Exception:
                    # A CLI can be signed out, missing, or too old to list models.
                    self._catalog[agent] = []
                del self._pending[agent]
        if not self._pending and (params.get('refresh') is True or monotonic() >= self._expires):
            tool_path = fresh_tool_path()
            installed = [agent for agent in agent_status(tool_path) if agent['installed']]
            self._catalog = {agent['id']: self._catalog[agent['id']] for agent in installed
                             if agent['id'] in self._catalog}
            self._pending = {agent['id']: self._workers.submit(self._read, agent, tool_path) for agent in installed}
            self._expires = monotonic() + 300
        return {'catalog': self._catalog.copy(), 'pending': list(self._pending)}

    def close(self):
        self._stopped.set()
        self._workers.shutdown(cancel_futures=True)
