"""Nonmodal native update controls. All network work runs outside the GUI thread."""
import json
import threading
from PySide6.QtCore import QObject, Qt, Signal, QUrl, QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QLabel, QPushButton, QPlainTextEdit, QVBoxLayout
from lyricsync import software_update as releases
from lyricsync.storage import atomic_json
from .native_theme import apply_dialog_theme

class UpdateController(QObject):
    completed = Signal(int,object)
    changed = Signal()

    def __init__(self, bridge, checker=None):
        super().__init__(bridge)
        self.preference=bridge.storage_dir/'software-updates.json'
        try:
            self.automatic=json.loads(self.preference.read_text('utf8')).get('automatic') is not False
        except (OSError, ValueError, AttributeError):
            self.automatic=True
        self.status=releases.UpdateStatus()
        self.checker=checker or releases.check_releases
        self.completion_id=0
        self.cancel=threading.Event()
        self.running=False
        self.closed=False
        self.dialog=None
        self.completed.connect(self._finished,Qt.ConnectionType.QueuedConnection)

    def set_automatic(self,enabled):
        enabled=bool(enabled)
        try:
            atomic_json(self.preference,{'automatic':enabled})
        except OSError:
            self.status=releases.UpdateStatus('unavailable','无法保存更新偏好','请检查当前配置目录的写入权限。')
        else:
            self.automatic=enabled
        self.changed.emit()

    def start(self):
        if self.automatic:
            QTimer.singleShot(900,lambda:self.check(automatic=True) if not self.closed and self.automatic else None)

    def check(self,automatic=False):
        if self.closed or self.running or (automatic and not self.automatic):
            return
        self.running=True
        self.request_was_automatic=automatic
        self.completion_id+=1
        request=self.completion_id
        self.status=releases.UpdateStatus('checking','正在检查官方发行版…')
        self.changed.emit()
        def worker():
            try:
                status=self.checker(self.cancel.is_set)
            except Exception:
                status=releases.UpdateStatus('unavailable','暂时无法检查更新','请稍后重试。')
            if not self.cancel.is_set():
                try:self.completed.emit(request,status)
                except RuntimeError:pass
        threading.Thread(target=worker,name='Lyria release metadata',daemon=True).start()

    def _finished(self,request,status):
        if self.closed or request!=self.completion_id:
            return
        self.running=False
        self.status=status
        self.changed.emit()
        if self.request_was_automatic and self.automatic and status.state=='available':
            self.show()

    def show(self):
        if self.dialog is None:
            self.dialog=SoftwareUpdateDialog(self)
        self.dialog.render()
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def open_download(self):
        value=self.status
        if value.state!='available':
            return False
        url=releases.installer_url(value.tag,value.asset)
        return bool(url and QDesktopServices.openUrl(QUrl(url)))

    def stop(self):
        self.closed=True
        self.cancel.set()
        if self.dialog:self.dialog.close()

class SoftwareUpdateDialog(QDialog):
    def __init__(self,service):
        super().__init__()
        self.service=service
        self.setObjectName('softwareUpdateDialog')
        self.setWindowTitle('软件更新')
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose,False)
        self.setMinimumWidth(440)
        self.resize(550,390)
        layout=QVBoxLayout(self)
        def label(name):
            w=QLabel()
            w.setObjectName(name)
            w.setTextFormat(Qt.TextFormat.PlainText)
            w.setWordWrap(True)
            layout.addWidget(w)
            return w
        self.version=label('updateCurrentVersion')
        self.title=label('updateStatusTitle')
        self.detail=label('updateStatusDetail')
        self.notes=QPlainTextEdit()
        self.notes.setObjectName('updateReleaseNotes')
        self.notes.setReadOnly(True)
        layout.addWidget(self.notes)
        self.auto=QCheckBox('启动时自动检查更新')
        self.auto.setObjectName('autoCheckUpdates')
        self.auto.toggled.connect(service.set_automatic)
        layout.addWidget(self.auto)
        self.check_btn=QPushButton('立即检查')
        self.check_btn.setObjectName('checkUpdatesNow')
        self.check_btn.clicked.connect(lambda:service.check())
        layout.addWidget(self.check_btn)
        self.download=QPushButton('下载 Windows x64 安装包')
        self.download.setObjectName('downloadWindowsInstaller')
        self.download.clicked.connect(service.open_download)
        layout.addWidget(self.download)
        box=QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        box.rejected.connect(self.hide)
        layout.addWidget(box)
        service.changed.connect(self.render)
        apply_dialog_theme(self)
        self.render()

    def render(self):
        state=self.service.status
        self.version.setText('当前版本  '+state.current_version)
        self.title.setText(state.title)
        self.detail.setText(state.detail)
        self.notes.setPlainText(state.notes or '此发行版未提供更新说明。')
        self.notes.setVisible(state.state=='available')
        self.download.setVisible(state.state=='available')
        self.check_btn.setEnabled(not self.service.running)
        self.auto.blockSignals(True)
        self.auto.setChecked(self.service.automatic)
        self.auto.blockSignals(False)
