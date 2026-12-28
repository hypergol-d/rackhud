# Copyright (c) 2026 HyprMini
"""Small atomic JSON stores; the application is the only writer."""
import json
import os
from pathlib import Path
import tempfile
import threading
import time

DISPLAY = {'mode': None, 'url': None, 'idle_return': 60, 'zoom': 1.0}
DEFAULT = {'phase': 'setup', 'country': None, 'tz': None, 'ssh': None,
           'hostname': None, 'display': DISPLAY, 'panel_side': 'left'}


def atomic_json(path, data, mode):
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            os.fchmod(out.fileno(), mode)
            json.dump(data, out, ensure_ascii=True, allow_nan=False)
            out.write('\n')
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
        dfd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _valid(data, secret):
    if not isinstance(data, dict):
        return False
    if secret:
        return isinstance(data.get('pins', {}), dict)
    display = data.get('display', DISPLAY)
    return (data.get('phase', 'setup') in ('setup', 'ready')
            and data.get('panel_side') in (None, 'left', 'right') and isinstance(display, dict)
            and display.get('mode') in (None, 'monitor', 'url', 'desktop')
            and (display.get('url') is None or isinstance(display['url'], str))
            and isinstance(display.get('idle_return', 60), int)
            and type(display.get('zoom', 1.0)) in (int, float)
            and 0.25 <= display.get('zoom', 1.0) <= 5)


class Store:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o750)
        self.lock = threading.RLock()
        self.config = self._load('config.json', DEFAULT)
        self.config['display'] = {**DISPLAY, **self.config['display']}
        self.secrets = self._load('secrets.json', {'pins': {}})

    def _load(self, name, defaults):
        path = self.directory / name
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if not _valid(data, name == 'secrets.json'):
                raise ValueError('invalid state')
            return {**defaults, **data}
        except FileNotFoundError:
            return defaults.copy()
        except (ValueError, UnicodeError, RecursionError):
            path.replace(path.with_name(f'{name}.corrupt-{time.time_ns()}'))
            return defaults.copy()

    def save(self, **changes):
        with self.lock:
            new = {**self.config, **changes}
            atomic_json(self.directory / 'config.json', new, 0o640)
            self.config = new

    def save_secrets(self, **changes):
        with self.lock:
            new = {**self.secrets, **changes}
            atomic_json(self.directory / 'secrets.json', new, 0o600)
            self.secrets = new
