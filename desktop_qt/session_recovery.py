"""Point the primary desktop session at its last completed, unsaved snapshot."""
from pathlib import Path
import json

from lyricsync.storage import atomic_json, confined_storage_file


class RecoveryNotice:
    _marker = 'active-recovery.json'

    def __init__(self, storage):
        self.storage = storage
        self.previous = self._read()

    def _target(self, data):
        name = data.get('file')
        if not isinstance(name, str) or not name.endswith('.recovery.lyria'):
            return None
        path = confined_storage_file(self.storage, name)
        stat = path.stat()
        if path.is_file() and stat.st_size == data.get('size') and stat.st_mtime_ns == data.get('mtime'):
            return path

    def _read(self):
        try:
            marker = confined_storage_file(self.storage, self._marker)
            if marker.is_file() and marker.stat().st_size <= 2048:
                data = json.loads(marker.read_text('utf-8'))
                if isinstance(data, dict) and self._target(data):
                    return data
        except (OSError, ValueError, RuntimeError):
            pass
        return None

    def restore_path(self):
        if self.previous:
            try:
                path = self._target(self.previous)
                if path:
                    return str(path)
            except (OSError, ValueError, RuntimeError):
                pass
        raise ValueError('上次的自动备份已变更或不存在，请从“恢复自动备份”中选择。')

    def enter_document(self, recovered_path=None):
        """Dismiss the action in memory, keeping a reopened backup until it is saved."""
        self.previous = None
        if recovered_path:
            data = self._read()
            if data:
                try:
                    if self._target(data) == Path(recovered_path).resolve():
                        return
                except (OSError, ValueError, RuntimeError):
                    pass
        self.update()

    def update(self, completed_backup=None):
        """Best effort only. Never remove a backup or fail an otherwise successful save."""
        try:
            marker = confined_storage_file(self.storage, self._marker)
            if completed_backup is None:
                marker.unlink(missing_ok=True)
            else:
                path = Path(completed_backup)
                if confined_storage_file(self.storage, path.name) != path.resolve():
                    return
                stat = path.stat()
                atomic_json(marker, dict(file=path.name, size=stat.st_size, mtime=stat.st_mtime_ns))
        except (OSError, ValueError, RuntimeError):
            pass
