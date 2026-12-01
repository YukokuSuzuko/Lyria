"""Read public Windows release metadata from the official Lyria GitHub repository."""
from dataclasses import dataclass
import http.client
import json
import re
from urllib.parse import quote
from . import __version__

HOST = 'api.github.com'
REPO = 'YukokuSuzuko/Lyria'
RELEASES = 'https://github.com/' + REPO + '/releases'
TAG = re.compile(r'v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?', re.ASCII)
MAX_BYTES = 4*1024*1024

def version_key(tag):
    if not isinstance(tag, str) or len(tag)>96:
        return None
    match = TAG.fullmatch(tag)
    if not match:
        return None
    major, minor, patch, suffix, _ = match.groups()
    parts = suffix.split('.') if suffix else []
    if any(p.isdigit() and len(p)>1 and p.startswith('0') for p in parts):
        return None
    return (int(major), int(minor), int(patch), not bool(suffix),
            tuple((0,int(p)) if p.isdigit() else (1,p) for p in parts))

def installer_url(tag, name):
    if version_key(tag) is None or not isinstance(name,str):
        return ''
    label=tag.removeprefix('v')
    core=label.split('-',1)[0].split('+',1)[0]
    allowed={f'Lyria-v{v}-{kind}Setup-x64.exe' for v in (label,core) for kind in ('Beta-','')}
    if name not in allowed:
        return ''
    return f'{RELEASES}/download/{quote(tag,safe=".-")}/{quote(name,safe=".-")}'

@dataclass(frozen=True)
class UpdateStatus:
    state: str = 'idle'
    title: str = '检查软件更新'
    detail: str = '从官方 GitHub Releases 检查 Windows x64 版本。'
    tag: str = ''
    asset: str = ''
    notes: str = ''
    current_version: str = __version__

def select_release(rows, current=__version__):
    current_key = version_key(current)
    if current_key is None:
        raise ValueError('当前版本号格式无效。')
    best = None
    for row in rows:
        if not isinstance(row,dict) or row.get('draft') is not False:
            continue
        tag=row.get('tag_name')
        key=version_key(tag)
        if key is None or not isinstance(row.get('assets'),list):
            continue
        for asset in row['assets']:
            if not isinstance(asset,dict) or asset.get('state')!='uploaded':
                continue
            name=asset.get('name')
            url=installer_url(tag,name)
            if not url or asset.get('browser_download_url')!=url:
                continue
            rank=(key, not bool(row.get('prerelease')), tag, name)
            if best is None or rank>best[0]:
                notes=row.get('body') if isinstance(row.get('body'),str) else ''
                best=rank,tag,name,''.join(c for c in notes[:12000] if c in '\n\t' or ord(c)>=32).strip()
    if best is None:
        return UpdateStatus('no_release','暂无可用的 Windows 发行版','官方列表中没有可验证的 Windows x64 完整安装包。',current_version=current)
    rank,tag,name,notes=best
    if rank[0]<=current_key:
        return UpdateStatus('current','未发现更高的公开版本',f'官方可用的最高 Windows 版本为 {tag}。',current_version=current)
    return UpdateStatus('available',f'发现新版本 {tag}',f'当前 {current}。点击按钮可在浏览器打开官方 Windows x64 安装包。',tag,name,notes,current)

def _page(page):
    connection=http.client.HTTPSConnection(HOST,timeout=6)
    try:
        connection.request('GET',f'/repos/{REPO}/releases?per_page=100&page={page}',
                           headers={'User-Agent':'Lyria-STUDIO-Update','Accept':'application/vnd.github+json'})
        response=connection.getresponse()
        if response.status in (403,429):
            raise PermissionError('GitHub 暂时限制访问，请稍后重试。')
        if response.status!=200:
            raise OSError(f'GitHub 返回 HTTP {response.status}。')
        data=response.read(MAX_BYTES+1)
        if len(data)>MAX_BYTES:
            raise ValueError('发行列表超出可验证范围。')
    finally:
        connection.close()
    rows=json.loads(data)
    if not isinstance(rows,list):
        raise ValueError('GitHub 返回的发行列表格式异常。')
    return rows

def check_releases(cancel=lambda:False, fetch=None, current=__version__):
    fetch=fetch or _page
    releases=[]
    try:
        for page in range(1,51):
            if cancel():
                return UpdateStatus('cancelled','更新检查已取消')
            rows=fetch(page)
            if not isinstance(rows,list) or len(rows)>100:
                raise ValueError('发行列表格式异常。')
            releases.extend(rows)
            if len(rows)<100:
                return select_release(releases,current)
        raise ValueError('发行列表过长，未能确认最高版本。')
    except PermissionError:
        return UpdateStatus('rate_limited','GitHub 限制了请求','稍后可再次手动检查。')
    except (OSError, http.client.HTTPException, ValueError, UnicodeError):
        return UpdateStatus('unavailable','暂时无法检查更新','网络、GitHub 服务或发行元数据暂不可用。请稍后重试。')
