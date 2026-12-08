"""GUI-independent .lyria document envelope; revisions are owned by the UI thread.

Autosave recovery is distinct from explicit Save and from an exported subtitle.
Workers receive immutable snapshots and must not mutate the live document.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
import uuid

from .model import Project
from .storage import atomic_bytes, atomic_json, canonical, confined_storage_file, protect_output, protected_project_inputs
import re

_SAFE_DOC_TOKEN_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$')
_WIN_RESERVED_NAMES = frozenset({
    'con', 'prn', 'aux', 'nul',
    *(f'com{i}' for i in range(1, 10)),
    *(f'lpt{i}' for i in range(1, 10)),
})


def safe_document_file_key(document_id: str) -> str:
    """Map any document_id to a traversal-proof single-token local file stem."""
    raw = str(document_id or '')
    if _SAFE_DOC_TOKEN_RE.fullmatch(raw) and raw.casefold() not in _WIN_RESERVED_NAMES:
        return raw
    return 'doc-' + hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]


def recovery_file_path(storage_dir, document_id: str, session_id: str | None = None) -> Path:
    key = safe_document_file_key(document_id)
    if session_id:
        sid = re.sub(r'[^A-Za-z0-9_-]', '', str(session_id))[:24]
        if not sid:
            raise ValueError('无效的恢复会话编号。')
        return confined_storage_file(storage_dir, f'{key}.s-{sid}.recovery.lyria')
    return confined_storage_file(storage_dir, f'{key}.recovery.lyria')


def pipeline_checkpoint_path(storage_dir, document_id: str, session_id: str | None = None) -> Path:
    key = safe_document_file_key(document_id)
    if session_id:
        sid = re.sub(r'[^A-Za-z0-9_-]', '', str(session_id))[:24]
        if not sid:
            raise ValueError('无效的恢复会话编号。')
        return confined_storage_file(storage_dir, f'{key}.s-{sid}.pipeline.lyricsync.json')
    return confined_storage_file(storage_dir, f'{key}.pipeline.lyricsync.json')

FORMAT = "org.lyria.project"
FORMAT_VERSION = 4
READABLE_FORMAT_VERSIONS = (2, 3, 4)
MAX_DOCUMENT_BYTES = 64 * 1024 * 1024
_SECRET_NAMES = {"key", "api_key", "apikey", "api-key", "token", "access_token",
                 "refresh_token", "secret", "client_secret", "password",
                 "authorization", "credentials", "credential"}


def _without_secrets(value):
    if isinstance(value, dict):
        return {k: _without_secrets(v) for k, v in value.items()
                if str(k).casefold() not in _SECRET_NAMES}
    if isinstance(value, (list, tuple)):
        return [_without_secrets(v) for v in value]
    return value


def _revision(value, name, minimum=-1):
    if type(value) is not int or value < minimum:
        raise ValueError(f'工程版本记录无效：{name}')
    return value


class DocumentConflictError(ValueError):
    """An independent writer changed a file this editor had opened."""


@dataclass
class _DiskBinding:
    # Worker-side save bookkeeping only. Never serialized in the project.
    path: str = ''
    fingerprint: tuple | None = None


class _Snapshot(dict):
    """Plain JSON payload plus a non-serialized, instance-specific save binding."""

    def fork(self):
        old_id = self['document_id']
        self['document_id'] = uuid.uuid4().hex
        self.binding = _DiskBinding()
        _rebind_candidates(self['source_candidates'], old_id, self['document_id'])


def _rebind_candidates(records, old_id, new_id):
    for record in records:
        if record.get('document_id') == old_id:
            record['document_id'] = new_id


def document_inputs(project):
    """Protect every active translation-pool source, including Save As/exports."""
    paths = protected_project_inputs(project)
    def pool_paths(settings, identities):
        sources = settings.get('translation_pool_sources', {}) if isinstance(settings, dict) else {}
        if isinstance(sources, dict):
            paths.extend(path for path, ids in sources.items() if isinstance(path, str)
                         and isinstance(ids, list) and any(isinstance(i, str) and i in identities for i in ids))
    pool_paths(project.settings, {t.id for t in project.translations})
    archives = project.settings.get('timeline_archives', [])
    for archive in archives if isinstance(archives, list) else ():
        body = archive.get('project', {}) if isinstance(archive, dict) else {}
        if isinstance(body, dict) and isinstance(body.get('translations'), list):
            pool_paths(body.get('settings'), {t['id'] for t in body['translations']
                                             if isinstance(t, dict) and isinstance(t.get('id'), str)})
    return list(dict.fromkeys(paths))


def remember_pool_source(project, path, ids, *, append=False):
    """IDs, not content equality, determine which imports are still active."""
    active = {t.id for t in project.translations}
    sources = project.settings.get('translation_pool_sources', {}) if append else {}
    kept = {key: [i for i in values if isinstance(i, str) and i in active]
            for key, values in (sources.items() if isinstance(sources, dict) else ()) if isinstance(key, str) and isinstance(values, list)}
    kept = {key: items for key, items in kept.items() if items}
    # A migrated v0.6.x project only knows its most recent import path.
    old_path = project.inputs.get('translation')
    new_ids = set(ids)
    if append and old_path and old_path not in kept:
        retained = [t.id for t in project.translations if t.id not in new_ids
                    and not t.subtitle_metadata.get('capsule_derived')]
        if retained:
            kept[old_path] = retained
    kept[path] = list(dict.fromkeys([*kept.get(path, ()), *ids]))
    project.settings['translation_pool_sources'] = kept


@contextmanager
def _write_lock(target):
    """Serialize compare, backup and replace across threads and app instances.

    Replacing a file changes its inode. The OS lock instead uses the stable,
    canonical target name. On Windows it must not depend on TEMP: separate
    installed releases may each override TEMP even in the same user session.
    """
    key = hashlib.sha256(canonical(target).encode()).hexdigest()
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        create = kernel.CreateMutexW
        create.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
        create.restype = wintypes.HANDLE
        wait = kernel.WaitForSingleObject
        wait.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        wait.restype = wintypes.DWORD
        release, close = kernel.ReleaseMutex, kernel.CloseHandle
        for call in (release, close):
            call.argtypes = (wintypes.HANDLE,)
            call.restype = wintypes.BOOL
        handle = create(None, False, 'Global\\Lyria.DocumentSave.' + key)
        if not handle and ctypes.get_last_error() == 5:  # ERROR_ACCESS_DENIED
            handle = create(None, False, 'Local\\Lyria.DocumentSave.' + key)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            status = wait(handle, 60000)
            if status == 0x102:  # WAIT_TIMEOUT: never fall back to an unlocked save.
                raise DocumentConflictError('另一实例仍在保存此工程；请稍后重试或另存为新文件。')
            if status not in (0, 0x80):  # WAIT_OBJECT_0 or WAIT_ABANDONED.
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                yield
            finally:
                release(handle)
        finally:
            close(handle)
        return

    import fcntl
    root = Path(tempfile.gettempdir()) / 'Lyria-document-write-locks'
    root.mkdir(exist_ok=True)
    with (root / key[:2]).open('a+b') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _read_bytes_and_version(path):
    # The content and its stat come from the same opened file, not two paths
    # that could refer to different inodes during an external rename.
    with Path(path).open('rb') as stream:
        before = os.fstat(stream.fileno())
        size = before.st_size
        if size > MAX_DOCUMENT_BYTES:
            raise ValueError('工程文件过大，超出读取上限')
        raw = stream.read(size + 1)
        info = os.fstat(stream.fileno())
        if len(raw) != size or size != info.st_size or before.st_mtime_ns != info.st_mtime_ns:
            raise DocumentConflictError('读取时原工程已被外部修改，请重新打开。')
    return raw, (info.st_mtime_ns, info.st_size, hashlib.sha256(raw).hexdigest())


@dataclass
class ProjectDocument:
    project: Project = field(default_factory=Project)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    revision: int = 0
    saved_revision: int = -1
    exported_revision: int = -1
    alignment_candidate: dict | None = None
    candidate_warning: str = ""
    source_candidates: list = field(default_factory=list)
    source_candidate_warning: str = ""
    entry_mode: str = 'ocr'
    _disk_binding: _DiskBinding = field(default_factory=_DiskBinding, init=False, repr=False, compare=False)
    _timeline_initialized: bool = field(default=False, init=False, repr=False, compare=False)

    @property
    def timeline_initialized_once(self):
        return self._timeline_initialized or self.project.settings.get('timeline_initialized_once') is True

    def remember_timeline_initialization(self):
        """Non-undoable document authority, separate from the editable body."""
        self._timeline_initialized = True

    @property
    def bound_path(self):
        return self._disk_binding.path

    def accept_saved_copy(self, snapshot):
        old_id = self.id
        self.id = snapshot['document_id']
        self._disk_binding = snapshot.binding
        _rebind_candidates(self.source_candidates, old_id, self.id)

    @property
    def main_timeline(self):
        return self.project.main_timeline

    def replace_project(self, project, *, touch=True):
        """Validated single-owner replacement for undo/import/apply operations.

        The document identity remains stable. UI consumers must rebind their
        editor to document.project after replacement; saved revision is untouched.
        """
        checked=self.validate_project(project)
        from .editing import record_source_edit_origins
        record_source_edit_origins(self.project, checked)
        if checked.to_dict()==self.project.to_dict():return False
        if self.timeline_initialized_once:
            self.remember_timeline_initialization()
        self.project=checked
        if touch:self.touch()
        return True

    def validate_project(self, project):
        """Return a fully checked detached project without mutating live state."""
        if not isinstance(project,Project):raise ValueError('无效的工程数据对象。')
        candidate=self.snapshot()
        candidate['project']=deepcopy(project.to_dict())
        return _validate_snapshot(candidate).project

    def touch(self):
        self.revision += 1
        return self.revision

    def mark_saved(self, revision):
        revision = _revision(revision, "saved", 0)
        if revision > self.revision:
            raise ValueError('保存状态版本号异常')
        self.saved_revision = max(self.saved_revision, revision)

    def mark_exported(self, revision):
        revision = _revision(revision, "exported", 0)
        if revision > self.revision:
            raise ValueError('导出状态版本号异常')
        self.exported_revision = max(self.exported_revision, revision)

    @property
    def close_reasons(self):
        reasons = []
        if self.revision != self.saved_revision:
            reasons.append("unsaved_changes")
        if self.project.mappings and self.revision != self.exported_revision:
            reasons.append("current_revision_not_exported")
        return reasons

    def snapshot(self, *, explicit_save=False):
        """Capture on the owner thread, then hand the result to a save worker.

        `explicit_save` records the revision contained in this saved file, without
        marking the live document saved until write success has been reported.
        """
        body = deepcopy(self.project.to_dict())
        # Do not filter user lyric strings; only secret-bearing metadata fields.
        body["settings"] = _without_secrets(body.get("settings", {}))
        body["api_records"] = _without_secrets(body.get("api_records", []))
        from .alignment_candidate import read_candidate
        candidate, _ = read_candidate(self.alignment_candidate)
        from .candidate_tracks import read_candidates
        source_candidates, _ = read_candidates(self.source_candidates)
        snapshot = _Snapshot({"alignment_candidate": candidate, "source_candidates": source_candidates, "format": FORMAT, "format_version": FORMAT_VERSION,
                "document_id": self.id, "revision": self.revision, "entry_mode": self.entry_mode,
                "saved_revision": self.revision if explicit_save else self.saved_revision,
                "exported_revision": self.exported_revision, "project": body})
        snapshot.binding = self._disk_binding
        snapshot.explicit = explicit_save
        snapshot.timeline_initialized_once = self.timeline_initialized_once
        return snapshot


def _validate_snapshot(obj):
    if not isinstance(obj, dict) or obj.get("format") != FORMAT:
        raise ValueError('不支持打开旧版或非 Lyria 格式的工程文件')
    if type(obj.get("format_version")) is not int or obj["format_version"] not in READABLE_FORMAT_VERSIONS:
        raise ValueError('当前软件版本不支持打开此工程文件')
    # v3 makes the association graph authoritative. Older applications reject
    # this envelope instead of silently rewriting only its compatibility mirror.
    if obj["format_version"] >= 3:
        body = obj.get("project")
        if not isinstance(body, dict) or not isinstance(body.get("alignment_graph"), dict):
            raise ValueError('v0.21 工程缺少权威关联图，不能从兼容时间轴静默恢复。')
    identity = obj.get("document_id")
    if not isinstance(identity, str) or not identity or len(identity) > 128:
        raise ValueError('工程文件编号无效')
    revision = _revision(obj.get("revision"), "current", 0)
    saved = _revision(obj.get("saved_revision"), "saved")
    exported = _revision(obj.get("exported_revision"), "exported")
    if max(saved, exported) > revision:
        raise ValueError('工程文件的保存版本号异常')
    try:
        if 'timebase' not in obj['project']:
            raise ValueError('工程文件缺少时间基准信息')
        project = Project.from_dict(obj["project"])
        project.validate_timeline()
        for rows in (project.lyrics, project.translations, project.visuals, project.mappings):
            identities = [r.id for r in rows]
            if any(not isinstance(i, str) or not i for i in identities) or len(set(identities)) != len(identities):
                raise ValueError('工程文件中存在空白或重复的条目编号')
            for row in rows:
                if hasattr(row, 'text') and not isinstance(row.text, str):
                    raise ValueError('工程文件中的歌词或识别文本格式无效')
                for value in (getattr(row,'start',None),getattr(row,'end',None)):
                    if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or value<0):
                        raise ValueError('工程文件中包含无效的时间数值')
        tables = {'translation_ids': {r.id:r for r in project.translations},
                  'lyric_ids': {r.id:r for r in project.lyrics},
                  'visual_ids': {r.id:r for r in project.visuals}}
        for row in project.mappings:
            for field_name,records in tables.items():
                refs=getattr(row,field_name)
                if not isinstance(refs,list) or any(not isinstance(i,str) or i not in records for i in refs):
                    raise ValueError('工程文件中的关联引用已损坏')
            if row.text_override is not None and not isinstance(row.text_override,str):
                raise ValueError('工程文件中的字幕文本格式无效')
            if not isinstance(row.text_segments,list):raise ValueError('工程文件中的拆分片段记录无效')
            for segment in row.text_segments:
                if not isinstance(segment,dict) or segment.get('id') not in tables['translation_ids']:
                    raise ValueError('工程文件中的拆分片段引用缺失')
                first,last=segment.get('start'),segment.get('end')
                text=tables['translation_ids'][segment['id']].text
                if type(first) is not int or type(last) is not int or not 0<=first<=last<=len(text):
                    raise ValueError('工程文件中的拆分文字位置超出范围')
        if not isinstance(project.inputs, dict) or any(not isinstance(v, str) for v in project.inputs.values()):
            raise ValueError('工程文件中的素材路径记录无效')
        if not isinstance(project.settings, dict):
            raise ValueError("工程设置无效")
        from .candidate_tracks import validate_decisions
        validate_decisions(project.settings.get('candidate_review_decisions', {}))
        links=project.settings.get('pending_text_splits',[]);mapping_ids={m.id for m in project.mappings}
        positions={m.id:n for n,m in enumerate(project.mappings)};outgoing=set();incoming=set()
        if not isinstance(links,list):raise ValueError('工程中的待分字记录格式无效')
        for link in links:
            if (not isinstance(link,dict) or set(link)!={'left','right'}
                    or not isinstance(link['left'],str) or not isinstance(link['right'],str)
                    or link['left'] not in mapping_ids or (link['right'] and link['right'] not in mapping_ids)
                    or link['left']==link['right']):raise ValueError('工程中的待分字引用无效')
            if (link['left'] in outgoing or (link['right'] and link['right'] in incoming)
                    or (link['right'] and positions[link['left']]>=positions[link['right']])):
                raise ValueError('工程中的待分字记录重复或顺序异常')
            outgoing.add(link['left'])
            if link['right']:incoming.add(link['right'])
        if any(not link['right'] and link['left'] in incoming for link in links):raise ValueError('工程中的待分字记录重复')
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError('工程文件已损坏或结构无效') from exc
    from .alignment_candidate import read_candidate
    candidate, warning = read_candidate(obj.get("alignment_candidate"))
    from .candidate_tracks import read_candidates
    source_candidates, source_warning = read_candidates(obj.get("source_candidates"))
    mode = obj.get('entry_mode')
    if mode not in ('ocr', 'audio', 'edit', 'separate'):
        mode = infer_entry_mode(project)
    return ProjectDocument(project, identity, revision, saved, exported, candidate, warning, source_candidates, source_warning, mode)


def infer_entry_mode(project):
    if project.visuals or project.settings.get('roi') or project.settings.get('ocr_regions'):
        return 'ocr'
    if project.inputs.get('audio') or project.video.get('media_kind')=='audio':
        return 'audio' if project.lyrics or not project.mappings else 'edit'
    if project.inputs.get('video'):
        return 'audio' if project.lyrics and not project.mappings else 'ocr'
    return 'edit' if project.mappings or project.lyrics or project.translations or project.settings.get('editing_grid_seconds') else 'ocr'


def write_document(snapshot, path, *, recovery_session: str | None = None):
    """Atomic compare-and-save. Only the disk binding advances on success."""
    binding = getattr(snapshot, 'binding', None)
    explicit = getattr(snapshot, 'explicit', False)
    doc = _validate_snapshot(deepcopy(dict(snapshot)))
    # Persist authority in the file, not in temporary or undoable project snapshots.
    if getattr(snapshot, 'timeline_initialized_once', False) is True:
        doc.project.settings['timeline_initialized_once'] = True
    safe = doc.snapshot(explicit_save=False)
    if recovery_session and not explicit:
        safe['recovery_session'] = str(recovery_session)
    protected = document_inputs(doc.project)
    target = protect_output(path, protected)
    key = canonical(target)

    def rotate_backup():
        expected = binding.fingerprint if binding is not None and binding.path == key else None
        try:
            raw, found = _read_bytes_and_version(target)
        except (FileNotFoundError, ValueError):
            if expected is not None:
                raise DocumentConflictError('原工程已被外部修改或删除；请另存为新文件。') from None
            return
        if expected is not None and found != expected:
            raise DocumentConflictError('原工程已被另一个实例或外部程序修改；请另存为新文件。')
        try:
            raw_obj = json.loads(raw.decode('utf-8-sig'))
            previous = _validate_snapshot(raw_obj)
        except (ValueError, TypeError):
            return
        old_ver = raw_obj.get('format_version') if isinstance(raw_obj, dict) else None
        if explicit and type(old_ver) is int and old_ver < FORMAT_VERSION:
            legacy_bak = target.with_name(f"{target.name}.v{old_ver}.bak")
            if not legacy_bak.exists():
                atomic_bytes(legacy_bak, raw, protected, max_bytes=MAX_DOCUMENT_BYTES)
            else:
                try:
                    existing_raw = legacy_bak.read_bytes()
                except OSError:
                    existing_raw = None
                if existing_raw != raw:
                    digest8 = hashlib.sha256(raw).hexdigest()[:8]
                    alt_bak = target.with_name(f"{target.name}.v{old_ver}.{digest8}.bak")
                    if not alt_bak.exists():
                        atomic_bytes(alt_bak, raw, protected, max_bytes=MAX_DOCUMENT_BYTES)
        prev_snap = previous.snapshot()
        if isinstance(raw_obj, dict) and isinstance(raw_obj.get('recovery_session'), str) and not explicit:
            prev_snap['recovery_session'] = raw_obj['recovery_session']
        atomic_json(target.with_name(target.name + ".bak"), prev_snap,
                    protected, max_bytes=MAX_DOCUMENT_BYTES)

    with _write_lock(target):
        atomic_json(target, safe, protected, max_bytes=MAX_DOCUMENT_BYTES,
                    before_replace=rotate_backup)
        if binding is not None and (explicit or binding.path == key):
            _, binding.fingerprint = _read_bytes_and_version(target)
            binding.path = key
    return doc.revision


def load_document(path, *, recover=False):
    target = Path(path)
    try:
        raw, version = _read_bytes_and_version(target)
        result = _validate_snapshot(json.loads(raw.decode('utf-8-sig')))
        result._disk_binding = _DiskBinding(canonical(target), version)
    except (OSError, ValueError, TypeError):
        if not recover:
            raise
        return load_document(target.with_name(target.name + ".bak"), recover=False)
    if result.project.settings.get('timeline_initialized_once') is True:
        # This wire setting belongs to the document lifecycle: do not inject it
        # into the editable Project body when performing a normal save/reopen.
        result.remember_timeline_initialization()
        del result.project.settings['timeline_initialized_once']
    root = target.resolve().parent
    result.project.inputs = {key: str(root / value) if value and not Path(value).is_absolute() else value
                             for key, value in result.project.inputs.items()}
    return result
