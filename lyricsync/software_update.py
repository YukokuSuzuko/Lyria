"""Read public Windows release metadata and incremental packages from the official Lyria GitHub repository."""
from dataclasses import dataclass
import http.client
import json
import re
import urllib.error
from urllib.parse import quote
import urllib.request
from . import __version__

HOST = 'api.github.com'
REPO = 'YukokuSuzuko/Lyria'
RELEASES = 'https://github.com/' + REPO + '/releases'
API_BASE = 'https://' + HOST
TAG = re.compile(r'v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?', re.ASCII)
MAX_BYTES = 4 * 1024 * 1024
_INCREMENTAL_ASSETS = frozenset({'manifest.json', 'app.zip', 'runtime.zip'})
_SHA256_DIGEST = re.compile(r'^sha256:([0-9a-fA-F]{64})$')


def version_key(tag):
    if not isinstance(tag, str) or len(tag) > 96:
        return None
    match = TAG.fullmatch(tag)
    if not match:
        return None
    major, minor, patch, suffix, _ = match.groups()
    parts = suffix.split('.') if suffix else []
    if any(p.isdigit() and len(p) > 1 and p.startswith('0') for p in parts):
        return None
    return (
        int(major), int(minor), int(patch), not bool(suffix),
        tuple((0, int(p)) if p.isdigit() else (1, p) for p in parts),
    )


def installer_url(tag, name):
    if version_key(tag) is None or not isinstance(name, str):
        return ''
    label = tag.removeprefix('v')
    core = label.split('-', 1)[0].split('+', 1)[0]
    allowed = {f'Lyria-v{v}-{kind}Setup-x64.exe' for v in (label, core) for kind in ('Beta-', '')}
    if name not in allowed:
        return ''
    return f'{RELEASES}/download/{quote(tag, safe=".-")}/{quote(name, safe=".-")}'


def release_asset_url(tag, name):
    """Verify an official release asset download URL (incremental or full Setup)."""
    setup_url = installer_url(tag, name)
    if setup_url:
        return setup_url
    if version_key(tag) is None or name not in _INCREMENTAL_ASSETS:
        return ''
    return f'{RELEASES}/download/{quote(tag, safe=".-")}/{quote(name, safe=".-")}'


@dataclass(frozen=True)
class UpdateStatus:
    state: str = 'idle'
    title: str = '检查软件更新'
    detail: str = '从官方 GitHub Releases 检查 Windows x64 版本。'
    tag: str = ''
    asset: str = ''
    notes: str = ''
    current_version: str = __version__
    manifest_url: str = ''
    app_zip_url: str = ''
    runtime_zip_url: str = ''
    manifest_sha256: str = ''
    app_zip_sha256: str = ''
    runtime_zip_sha256: str = ''


def select_release(rows, current=__version__):
    current_key = version_key(current)
    if current_key is None:
        raise ValueError('当前版本号格式无效。')
    best = None
    for row in rows:
        if not isinstance(row, dict) or row.get('draft') is not False:
            continue
        tag = row.get('tag_name')
        key = version_key(tag)
        if key is None or not isinstance(row.get('assets'), list):
            continue
        verified_assets = {}
        verified_digests = {}
        setup_asset = None
        for asset in row['assets']:
            if not isinstance(asset, dict) or asset.get('state') != 'uploaded':
                continue
            name = asset.get('name')
            url = release_asset_url(tag, name)
            if not url or asset.get('browser_download_url') != url:
                continue
            verified_assets[name] = url
            raw_digest = asset.get('digest')
            if isinstance(raw_digest, str):
                m_dig = _SHA256_DIGEST.fullmatch(raw_digest.strip())
                if m_dig:
                    verified_digests[name] = m_dig.group(1).lower()
            if installer_url(tag, name):
                setup_asset = name
        if setup_asset is None:
            continue
        rank = (key, not bool(row.get('prerelease')), tag, setup_asset)
        if best is None or rank > best[0]:
            notes = row.get('body') if isinstance(row.get('body'), str) else ''
            clean_notes = ''.join(c for c in notes[:12000] if c in '\n\t' or ord(c) >= 32).strip()
            manifest_url = verified_assets.get('manifest.json', '')
            app_zip_url = verified_assets.get('app.zip', '')
            runtime_zip_url = verified_assets.get('runtime.zip', '')
            manifest_sha = verified_digests.get('manifest.json', '')
            app_zip_sha = verified_digests.get('app.zip', '')
            runtime_zip_sha = verified_digests.get('runtime.zip', '')
            if not (manifest_url and app_zip_url):
                manifest_url = app_zip_url = runtime_zip_url = ''
                manifest_sha = app_zip_sha = runtime_zip_sha = ''
            best = rank, tag, setup_asset, clean_notes, manifest_url, app_zip_url, runtime_zip_url, manifest_sha, app_zip_sha, runtime_zip_sha
    if best is None:
        return UpdateStatus('no_release', '暂无可用的 Windows 发行版', '官方列表中没有可验证的 Windows x64 完整安装包。', current_version=current)
    rank, tag, name, notes, mf_url, app_url, rt_url, mf_sha, app_sha, rt_sha = best
    if rank[0] <= current_key:
        return UpdateStatus('current', '未发现更高的公开版本', f'官方可用的最高 Windows 版本为 {tag}。', current_version=current)
    if mf_url and app_url:
        detail = f'当前 {current}。支持应用内原地增量一键更新，也可在浏览器下载完整安装包。'
    else:
        detail = f'当前 {current}。点击按钮可在浏览器打开官方 Windows x64 安装包。'
    return UpdateStatus('available', f'发现新版本 {tag}', detail, tag, name, notes, current, mf_url, app_url, rt_url, mf_sha, app_sha, rt_sha)


def _page(page, *, opener=None):
    url = f'{API_BASE}/repos/{REPO}/releases?per_page=100&page={page}'
    req = urllib.request.Request(
        url,
        headers={'User-Agent': 'Lyria-STUDIO-Update', 'Accept': 'application/vnd.github+json'},
        method='GET',
    )
    active_opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler())
    try:
        try:
            response_ctx = active_opener.open(req, timeout=6)
        except (OSError, urllib.error.URLError, http.client.HTTPException) as exc:
            if opener is not None or not urllib.request.getproxies():
                raise
            if isinstance(exc, urllib.error.HTTPError) and exc.code not in (407, 502, 503, 504):
                raise
            response_ctx = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=6)
        with response_ctx as response:
            status = getattr(response, 'status', 200)
            if status in (403, 429):
                raise PermissionError('GitHub 暂时限制访问，请稍后重试。')
            if status != 200:
                raise OSError(f'GitHub 返回 HTTP {status}。')
            data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError('发行列表超出可验证范围。')
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            raise PermissionError('GitHub 暂时限制访问，请稍后重试。') from exc
        raise OSError(f'GitHub 返回 HTTP {exc.code}。') from exc
    except urllib.error.URLError as exc:
        raise OSError(str(exc.reason or exc)) from exc
    rows = json.loads(data)
    if not isinstance(rows, list):
        raise ValueError('GitHub 返回的发行列表格式异常。')
    return rows


def check_releases(cancel=lambda: False, fetch=None, current=__version__):
    fetch = fetch or _page
    releases = []
    try:
        for page in range(1, 51):
            if cancel():
                return UpdateStatus('cancelled', '更新检查已取消')
            rows = fetch(page)
            if not isinstance(rows, list) or len(rows) > 100:
                raise ValueError('发行列表格式异常。')
            releases.extend(rows)
            if len(rows) < 100:
                return select_release(releases, current)
        raise ValueError('发行列表过长，未能确认最高版本。')
    except PermissionError:
        return UpdateStatus('rate_limited', 'GitHub 限制了请求', '稍后可再次手动检查。')
    except (OSError, http.client.HTTPException, ValueError, UnicodeError):
        return UpdateStatus('unavailable', '暂时无法检查更新', '网络、GitHub 服务或发行元数据暂不可用。请稍后重试。')
