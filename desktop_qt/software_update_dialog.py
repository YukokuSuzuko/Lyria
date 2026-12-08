"""Nonmodal native update controls. All network work runs outside the GUI thread."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from PySide6.QtCore import QObject, Qt, Signal, QUrl, QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton,
    QPlainTextEdit, QVBoxLayout,
)
from lyricsync import software_update as releases
from lyricsync.storage import atomic_json
from .native_theme import apply_dialog_theme


def find_updater_executable(explicit=None) -> Path | None:
    """Locate LyriaUpdater.exe beside the frozen entry executable or package root."""
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env_path = os.environ.get('LYRIA_UPDATER_EXE', '').strip()
    if env_path:
        candidates.append(Path(env_path))
    if getattr(sys, 'frozen', False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend([
            exe_dir / 'LyriaUpdater.exe',
            exe_dir.parent / 'LyriaUpdater.exe',
            exe_dir / '_internal' / 'LyriaUpdater.exe',
        ])
    else:
        src_root = Path(__file__).resolve().parents[1]
        candidates.append(src_root / 'packaging' / 'updater' / 'LyriaUpdater.exe')
    for path in candidates:
        if path.is_file():
            return path.resolve()
    return None


class UpdateController(QObject):
    completed = Signal(int, object)
    changed = Signal()

    def __init__(self, bridge, checker=None, updater_locator=None, launcher=None):
        super().__init__(bridge)
        self.bridge = bridge
        self.preference = bridge.storage_dir / 'software-updates.json'
        try:
            self.automatic = json.loads(self.preference.read_text('utf8')).get('automatic') is not False
        except (OSError, ValueError, AttributeError):
            self.automatic = True
        self.status = releases.UpdateStatus()
        self.checker = checker or releases.check_releases
        self._locate_updater = updater_locator or find_updater_executable
        self._launch_updater = launcher or (lambda cmd: subprocess.Popen(cmd, close_fds=True))
        self.completion_id = 0
        self.cancel = threading.Event()
        self.running = False
        self.closed = False
        self.dialog = None
        self.completed.connect(self._finished, Qt.ConnectionType.QueuedConnection)

    def set_automatic(self, enabled):
        enabled = bool(enabled)
        try:
            atomic_json(self.preference, {'automatic': enabled})
        except OSError:
            self.status = releases.UpdateStatus('unavailable', '无法保存更新偏好', '请检查当前配置目录的写入权限。')
        else:
            self.automatic = enabled
        self.changed.emit()

    def start(self):
        if self.automatic:
            QTimer.singleShot(900, lambda: self.check(automatic=True) if not self.closed and self.automatic else None)

    def check(self, automatic=False):
        if self.closed or self.running or (automatic and not self.automatic):
            return
        self.running = True
        self.request_was_automatic = automatic
        self.completion_id += 1
        request = self.completion_id
        self.status = releases.UpdateStatus('checking', '正在检查官方发行版…')
        self.changed.emit()

        def worker():
            try:
                status = self.checker(self.cancel.is_set)
            except Exception:
                status = releases.UpdateStatus('unavailable', '暂时无法检查更新', '请稍后重试。')
            if not self.cancel.is_set():
                try:
                    self.completed.emit(request, status)
                except RuntimeError:
                    pass

        threading.Thread(target=worker, name='Lyria release metadata', daemon=True).start()

    def _finished(self, request, status):
        if self.closed or request != self.completion_id:
            return
        self.running = False
        self.status = status
        self.changed.emit()
        if self.request_was_automatic and self.automatic and status.state == 'available':
            self.show()

    def show(self):
        if self.dialog is None:
            self.dialog = SoftwareUpdateDialog(self)
        self.dialog.render()
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def _target_install_root(self, install_root=None) -> Path:
        if install_root is not None:
            return Path(install_root).resolve()
        if getattr(sys, 'frozen', False):
            return Path(sys.executable).resolve().parent.parent
        return Path(__file__).resolve().parents[1]

    def is_museum_install(self, install_root=None) -> bool:
        from lyricsync.portable_profile import is_museum_archive
        return is_museum_archive(self._target_install_root(install_root))

    def can_in_app_update(self, *, install_root=None) -> bool:
        value = self.status
        return (
            value.state == 'available'
            and bool(value.manifest_url and value.app_zip_url)
            and self._locate_updater() is not None
            and not self.is_museum_install(install_root)
        )

    def apply_in_place_update(self, *, install_root=None, exit_after_launch=True, _confirmed_discard=False) -> bool:
        value = self.status
        if value.state != 'available' or not value.manifest_url or not value.app_zip_url:
            return False
        root_path = self._target_install_root(install_root)
        if self.is_museum_install(root_path):
            err = getattr(self.bridge, '_error', None)
            if callable(err):
                err('当前程序位于博物馆只读归档目录，已禁止原位覆盖更新；请点击「前往下载页面」获取独立新版副本。')
            return False
        updater = self._locate_updater()
        if updater is None or not Path(updater).is_file():
            return False
        has_pending = getattr(self.bridge, '_has_close_reasons', None)
        save_running = bool(getattr(self.bridge, '_save_running', False) or getattr(self.bridge, '_save_pending', False))
        if _confirmed_discard and save_running:
            runner = getattr(self.bridge, '_run_after_explicit_saves', None)
            if callable(runner):
                runner(lambda: self.apply_in_place_update(
                    install_root=install_root,
                    exit_after_launch=exit_after_launch,
                    _confirmed_discard=True,
                ))
            return False
        if save_running or (not _confirmed_discard and callable(has_pending) and has_pending()):
            if hasattr(self.bridge, '_show_close'):
                def _resume_update():
                    if getattr(self.bridge, '_save_running', False) or getattr(self.bridge, '_save_pending', False):
                        self.bridge._run_after_explicit_saves(lambda: self.apply_in_place_update(
                            install_root=install_root,
                            exit_after_launch=exit_after_launch,
                            _confirmed_discard=True,
                        ))
                    else:
                        self.apply_in_place_update(
                            install_root=install_root,
                            exit_after_launch=exit_after_launch,
                            _confirmed_discard=True,
                        )
                self.bridge._continuation = _resume_update
                self.bridge._show_close()
            return False

        temp_dir = Path(tempfile.gettempdir()) / f'LyriaUpdater-{uuid.uuid4().hex[:12]}'
        temp_dir.mkdir(parents=True, exist_ok=True)
        temp_updater = temp_dir / 'LyriaUpdater.exe'
        shutil.copy2(updater, temp_updater)

        cmd = [
            str(temp_updater),
            '--mode', 'in-app',
            '--install-root', str(root_path),
            '--wait-pid', str(os.getpid()),
            '--manifest-url', value.manifest_url,
            '--app-url', value.app_zip_url,
        ]
        manifest_sha = getattr(value, 'manifest_sha256', '')
        if manifest_sha:
            cmd.extend(['--manifest-sha256', manifest_sha])
        app_sha = getattr(value, 'app_zip_sha256', '')
        if app_sha:
            cmd.extend(['--app-sha256', app_sha])
        if value.runtime_zip_url:
            cmd.extend(['--runtime-url', value.runtime_zip_url])
            rt_sha = getattr(value, 'runtime_zip_sha256', '')
            if rt_sha:
                cmd.extend(['--runtime-sha256', rt_sha])
        if getattr(sys, 'frozen', False):
            cmd.extend(['--restart-exe', str(root_path / 'app' / 'Lyria.exe')])
        self._launch_updater(cmd)
        if exit_after_launch:
            quit_fn = getattr(self.bridge, '_begin_quit', self.bridge.shutdown)
            QTimer.singleShot(50, quit_fn)
        return True

    def open_download(self):
        value = self.status
        if value.state != 'available':
            return False
        url = releases.installer_url(value.tag, value.asset)
        return bool(url and QDesktopServices.openUrl(QUrl(url)))

    def stop(self):
        self.closed = True
        self.cancel.set()
        if self.dialog:
            self.dialog.close()


class SoftwareUpdateDialog(QDialog):
    def __init__(self, service):
        super().__init__()
        self.service = service
        self.setObjectName('softwareUpdateDialog')
        self.setWindowTitle('软件更新')
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setMinimumWidth(460)
        self.resize(560, 420)
        layout = QVBoxLayout(self)

        def label(name):
            w = QLabel()
            w.setObjectName(name)
            w.setTextFormat(Qt.TextFormat.PlainText)
            w.setWordWrap(True)
            layout.addWidget(w)
            return w

        self.version = label('updateCurrentVersion')
        self.title = label('updateStatusTitle')
        self.detail = label('updateStatusDetail')
        self.notes = QPlainTextEdit()
        self.notes.setObjectName('updateReleaseNotes')
        self.notes.setReadOnly(True)
        layout.addWidget(self.notes)
        self.auto = QCheckBox('启动时自动检查更新')
        self.auto.setObjectName('autoCheckUpdates')
        self.auto.toggled.connect(service.set_automatic)
        layout.addWidget(self.auto)

        btn_row = QHBoxLayout()
        self.check_btn = QPushButton('立即检查')
        self.check_btn.setObjectName('checkUpdatesNow')
        self.check_btn.clicked.connect(lambda: service.check())
        btn_row.addWidget(self.check_btn)

        self.in_app_update = QPushButton('立即更新')
        self.in_app_update.setObjectName('applyInAppUpdate')
        self.in_app_update.setProperty('primary', True)
        self.in_app_update.clicked.connect(lambda: service.apply_in_place_update())
        btn_row.addWidget(self.in_app_update)

        self.download = QPushButton('下载 Windows x64 安装包')
        self.download.setObjectName('downloadWindowsInstaller')
        self.download.clicked.connect(service.open_download)
        btn_row.addWidget(self.download)
        layout.addLayout(btn_row)

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        box.rejected.connect(self.hide)
        layout.addWidget(box)
        service.changed.connect(self.render)
        apply_dialog_theme(self)
        self.render()

    def render(self):
        state = self.service.status
        self.version.setText('当前版本  ' + state.current_version)
        self.title.setText(state.title)
        detail = state.detail
        if state.state == 'available' and self.service.is_museum_install():
            detail = (detail + '\n' if detail else '') + '当前运行于博物馆只读归档目录，已禁用原位覆盖更新，请下载独立安装包或便携包。'
        self.detail.setText(detail)
        self.notes.setPlainText(state.notes or '此发行版未提供更新说明。')
        self.notes.setVisible(state.state == 'available')
        self.in_app_update.setVisible(self.service.can_in_app_update())
        self.download.setVisible(state.state == 'available')
        self.check_btn.setEnabled(not self.service.running)
        self.auto.blockSignals(True)
        self.auto.setChecked(self.service.automatic)
        self.auto.blockSignals(False)
