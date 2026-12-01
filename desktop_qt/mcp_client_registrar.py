"""One-click MCP client registration with automatic backup and atomic merge."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
from typing import Any

from lyricsync.storage import atomic_json, atomic_text


SUPPORTED_CLIENTS: tuple[tuple[str, str], ...] = (
    ('antigravity', 'Antigravity'),
    ('codex', 'Codex'),
    ('cursor', 'Cursor'),
    ('claude_desktop', 'Claude Desktop'),
)


def _resolve_roots(home_dir: str | Path | None = None, appdata_dir: str | Path | None = None) -> tuple[Path, Path]:
    home = Path(home_dir) if home_dir is not None else Path.home()
    if appdata_dir is not None:
        appdata = Path(appdata_dir)
    else:
        raw = os.environ.get('APPDATA', '')
        appdata = Path(raw) if raw else home / 'AppData' / 'Roaming'
    return home, appdata


def client_config_path(
    client_key: str,
    *,
    home_dir: str | Path | None = None,
    appdata_dir: str | Path | None = None,
) -> Path:
    home, appdata = _resolve_roots(home_dir, appdata_dir)
    if client_key == 'antigravity':
        return home / '.gemini' / 'antigravity' / 'mcp_config.json'
    if client_key == 'codex':
        return home / '.codex' / 'config.toml'
    if client_key == 'cursor':
        return home / '.cursor' / 'mcp.json'
    if client_key == 'claude_desktop':
        return appdata / 'Claude' / 'claude_desktop_config.json'
    raise ValueError(f'不支持一键注册的客户端类型：{client_key!r}')


def _backup_existing(path: Path) -> str:
    if not path.is_file():
        return ''
    backup = Path(str(path) + '.lyria.bak')
    shutil.copy2(path, backup)
    return str(backup)


def _toml_lyria_block(endpoint: str, token: str = '') -> list[str]:
    lines = [
        '[mcp_servers.lyria]',
        f'url = {json.dumps(endpoint)}',
    ]
    clean_token = (token or '').strip()
    if clean_token:
        lines.append(f'http_headers = {{ Authorization = {json.dumps("Bearer " + clean_token)} }}')
    return lines


def _strip_toml_lyria_sections(text: str) -> tuple[list[str], bool]:
    kept: list[str] = []
    skipping = False
    found = False
    header_re = re.compile(r'^\s*\[([^\[\]]+)\]\s*(?:#.*)?$')
    for line in text.splitlines():
        m = header_re.match(line)
        if m:
            sec = m.group(1).strip()
            if sec == 'mcp_servers.lyria' or sec.startswith('mcp_servers.lyria.'):
                skipping = True
                found = True
                continue
            skipping = False
        if not skipping:
            kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    return kept, found


def _read_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    raw = path.read_text(encoding='utf-8-sig').strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f'配置文件顶层必须是 JSON 对象：{path}')
    return data


def detect_clients(
    *,
    home_dir: str | Path | None = None,
    appdata_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    result = []
    for key, label in SUPPORTED_CLIENTS:
        cfg_path = client_config_path(key, home_dir=home_dir, appdata_dir=appdata_dir)
        registered = False
        if cfg_path.is_file():
            try:
                if key == 'codex':
                    txt = cfg_path.read_text(encoding='utf-8-sig')
                    _, registered = _strip_toml_lyria_sections(txt)
                else:
                    data = _read_json_dict(cfg_path)
                    servers = data.get('mcpServers')
                    registered = isinstance(servers, dict) and 'lyria' in servers
            except Exception:
                registered = False
        result.append({
            'key': key,
            'label': label,
            'path': str(cfg_path),
            'exists': cfg_path.is_file() or cfg_path.parent.is_dir(),
            'registered': registered,
        })
    return result


def register_client(
    client_key: str,
    endpoint: str,
    token: str = '',
    *,
    home_dir: str | Path | None = None,
    appdata_dir: str | Path | None = None,
) -> dict[str, Any]:
    path = client_config_path(client_key, home_dir=home_dir, appdata_dir=appdata_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_path = _backup_existing(path)

    if client_key == 'codex':
        existing = path.read_text(encoding='utf-8-sig') if path.is_file() else ''
        kept, _ = _strip_toml_lyria_sections(existing)
        block = _toml_lyria_block(endpoint, token)
        out_lines = kept + ([''] if kept else []) + block
        atomic_text(path, '\n'.join(out_lines) + '\n')
    else:
        data = _read_json_dict(path)
        servers = data.get('mcpServers')
        if servers is None:
            servers = {}
            data['mcpServers'] = servers
        elif not isinstance(servers, dict):
            raise ValueError(f'{path} 中的 mcpServers 不是 JSON 对象，请先检查原配置。')

        entry: dict[str, Any] = (
            {'serverUrl': endpoint} if client_key == 'antigravity' else {'url': endpoint}
        )
        clean_token = (token or '').strip()
        if clean_token:
            entry['headers'] = {'Authorization': f'Bearer {clean_token}'}
        servers['lyria'] = entry
        atomic_json(path, data)

    return {
        'ok': True,
        'client': client_key,
        'path': str(path),
        'backup_path': backup_path,
        'registered': True,
    }


def unregister_client(
    client_key: str,
    *,
    home_dir: str | Path | None = None,
    appdata_dir: str | Path | None = None,
) -> dict[str, Any]:
    path = client_config_path(client_key, home_dir=home_dir, appdata_dir=appdata_dir)
    if not path.is_file():
        return {
            'ok': True,
            'client': client_key,
            'path': str(path),
            'backup_path': '',
            'registered': False,
        }

    backup_path = _backup_existing(path)
    if client_key == 'codex':
        existing = path.read_text(encoding='utf-8-sig')
        kept, removed = _strip_toml_lyria_sections(existing)
        if removed:
            atomic_text(path, ('\n'.join(kept) + '\n') if kept else '')
    else:
        data = _read_json_dict(path)
        servers = data.get('mcpServers')
        if isinstance(servers, dict) and 'lyria' in servers:
            servers.pop('lyria', None)
            atomic_json(path, data)

    return {
        'ok': True,
        'client': client_key,
        'path': str(path),
        'backup_path': backup_path,
        'registered': False,
    }
