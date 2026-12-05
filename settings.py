"""Portable local settings. Reading configuration never creates a file."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load_config():
    path = Path(os.environ.get('LUMINE_CONFIG') or ROOT / 'config.local.json')
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict):
        raise ValueError('Local configuration must be a JSON object.')
    return data


def assets_root():
    value = os.environ.get('LUMINE_ASSETS_ROOT') or load_config().get('assets_root')
    path = Path(value).expanduser() if value else ROOT
    return (ROOT / path).resolve() if not path.is_absolute() else path.resolve()


def console_port():
    value = os.environ.get('LUMINE_PORT') or load_config().get('port', 18764)
    if isinstance(value, bool):
        raise ValueError('Port must be an integer from 1024 to 65535.')
    port = int(value)
    if not 1024 <= port <= 65535:
        raise ValueError('Port must be an integer from 1024 to 65535.')
    return port


def game_paths():
    values = load_config().get('game_paths', {})
    if not isinstance(values, dict):
        raise ValueError('game_paths must map game IDs to executable paths.')
    result = {}
    for game_id, filename in values.items():
        if not isinstance(game_id, str) or not isinstance(filename, str):
            raise ValueError('Game IDs and executable paths must be strings.')
        path = Path(filename).expanduser()
        if not path.is_absolute() or path.suffix.lower() != '.exe':
            raise ValueError('Game paths must be absolute .exe paths.')
        result[game_id] = (str(path),)
    return result
