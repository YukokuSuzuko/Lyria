"""Native Moonlit Lilac MCP service panel for Lyria STUDIO."""
from __future__ import annotations

import json
import secrets

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import carbon_widgets as c
from .mcp_client_registrar import (
    SUPPORTED_CLIENTS,
    detect_clients,
    register_client,
    unregister_client,
)


_MANUAL_CLIENT_OPTIONS = (
    ('通用 MCP 客户端 (Streamable HTTP)', 'generic'),
    ('Antigravity', 'antigravity'),
    ('Codex', 'codex'),
    ('Claude Desktop', 'claude_desktop'),
    ('Cursor', 'cursor'),
)


class McpSettingsDialog(QDialog):
    """Intuitive MCP service toggle, security controls, one-click registration, and manual config."""

    def __init__(self, bridge, parent=None, *, home_dir=None, appdata_dir=None) -> None:
        super().__init__(parent)
        self.setObjectName('McpSettingsDialog')
        self.setWindowTitle('AI / MCP 本地接口')
        self.resize(640, 560)
        self.bridge = bridge
        self.mcp = bridge._mcp_bridge
        self._home_dir = home_dir
        self._appdata_dir = appdata_dir
        self._syncing = False

        root = c.layout(self, vertical=True, margins=(0, 0, 0, 0), space=0)
        body_wrap = QWidget()
        body_wrap.setObjectName('carbonBody')
        body = c.layout(body_wrap, vertical=True, margins=(16, 14, 16, 14), space=12)
        root.addWidget(body_wrap, 1)

        # Card 1: Service control & security
        service_card = c.card(body)
        header_row, _ = c.header(
            service_card,
            '本地 MCP 服务',
            '仅监听本机 127.0.0.1 回环端口',
        )
        self.status_badge = c.label('未开启', 'pill')
        self.status_badge.setObjectName('mcpStatusLabel')
        header_row.insertWidget(header_row.count() - 1, self.status_badge)

        svc_box = c.band(service_card, margin=(14, 10, 14, 12), gap=10)
        svc_col = QVBoxLayout()
        svc_col.setSpacing(10)
        svc_box.addLayout(svc_col, 1)

        port_row = QHBoxLayout()
        port_row.setSpacing(10)
        port_label = c.label('监听端口', '')
        self.port_spin = QSpinBox()
        self.port_spin.setObjectName('mcpPortSpin')
        self.port_spin.setRange(1024, 65535)
        self.port_spin.setMinimumWidth(115)
        self.toggle_btn = c.button('开启服务', self._toggle_service, role='primary', name='mcpToggleButton')
        self.toggle_btn.setMinimumWidth(112)
        port_row.addWidget(port_label)
        port_row.addWidget(self.port_spin)
        port_row.addStretch(1)
        port_row.addWidget(self.toggle_btn)
        svc_col.addLayout(port_row)

        self.readonly_check = QCheckBox('只读安全模式（开启后仅允许查询与质检，禁止 AI 修改工程）')
        self.readonly_check.setObjectName('mcpReadOnlyCheck')
        svc_col.addWidget(self.readonly_check)

        form = QFormLayout()
        form.setContentsMargins(0, 2, 0, 0)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        token_row = QWidget()
        token_layout = QHBoxLayout(token_row)
        token_layout.setContentsMargins(0, 0, 0, 0)
        token_layout.setSpacing(6)
        self.token_edit = QLineEdit()
        self.token_edit.setObjectName('mcpTokenEdit')
        self.token_edit.setPlaceholderText('可选 Bearer 访问令牌（留空表示不启用鉴权）')
        self.gen_token_btn = c.button('生成令牌', self._generate_token, role='soft', name='mcpGenerateTokenButton')
        self.clear_token_btn = c.button('清空', self._clear_token, role='quiet', name='mcpClearTokenButton')
        token_layout.addWidget(self.token_edit, 1)
        token_layout.addWidget(self.gen_token_btn)
        token_layout.addWidget(self.clear_token_btn)
        form.addRow('访问令牌', token_row)
        svc_col.addLayout(form)

        self.python_exec_check = QCheckBox('允许高级脚本执行 (execute_python，须关闭只读且配置令牌)')
        self.python_exec_check.setObjectName('mcpPythonExecCheck')
        svc_col.addWidget(self.python_exec_check)

        self.endpoint_hint = c.label('', 'muted', wrap=True)
        self.endpoint_hint.setObjectName('mcpEndpointHint')
        svc_col.addWidget(self.endpoint_hint)

        # Card 2: One-click client registration
        reg_card = c.card(body)
        reg_header, _ = c.header(
            reg_card,
            '一键接入本机客户端',
            '只需注册一次，以后开启服务即可直连',
        )
        reg_box = c.band(reg_card, margin=(14, 10, 14, 12), gap=8)
        reg_col = QVBoxLayout()
        reg_col.setSpacing(8)
        reg_box.addLayout(reg_col, 1)

        reg_row = QHBoxLayout()
        reg_row.setSpacing(8)
        self.client_combo = QComboBox()
        self.client_combo.setObjectName('mcpClientCombo')
        for key, title in SUPPORTED_CLIENTS:
            self.client_combo.addItem(title, key)
        self.register_btn = c.button('一键注册', self._register_selected_client, role='soft', name='mcpRegisterClientButton')
        self.unregister_btn = c.button('移除注册', self._unregister_selected_client, role='quiet', name='mcpUnregisterClientButton')
        reg_row.addWidget(self.client_combo, 1)
        reg_row.addWidget(self.register_btn)
        reg_row.addWidget(self.unregister_btn)
        reg_col.addLayout(reg_row)

        self.registrar_status = c.label('', 'muted', wrap=True)
        self.registrar_status.setObjectName('mcpRegistrarStatusLabel')
        reg_col.addWidget(self.registrar_status)

        # Card 3: Collapsible manual configuration
        manual_card = c.card(body)
        manual_header = c.band(manual_card, margin=(14, 8, 14, 8), gap=8)
        self.manual_toggle_btn = c.button('展开手动配置 (高级)', self._toggle_manual_drawer, role='quiet', name='mcpManualToggleButton')
        self.manual_client_combo = QComboBox()
        self.manual_client_combo.setObjectName('mcpManualClientCombo')
        for title, key in _MANUAL_CLIENT_OPTIONS:
            self.manual_client_combo.addItem(title, key)
        self.manual_client_combo.setVisible(False)
        manual_header.addWidget(self.manual_toggle_btn)
        manual_header.addStretch(1)
        manual_header.addWidget(self.manual_client_combo)

        self.manual_container = QWidget()
        self.manual_container.setObjectName('mcpManualContainer')
        self.manual_container.setVisible(False)
        manual_layout = c.layout(self.manual_container, vertical=True, margins=(14, 4, 14, 12), space=8)
        self.config_preview = QPlainTextEdit()
        self.config_preview.setObjectName('mcpConfigPreview')
        self.config_preview.setReadOnly(True)
        self.config_preview.setMinimumHeight(110)
        mono = QFont('Consolas')
        if not mono.exactMatch():
            mono = QFont('Courier New')
        mono.setPointSize(10)
        self.config_preview.setFont(mono)
        manual_layout.addWidget(self.config_preview)

        copy_row = QHBoxLayout()
        copy_row.addStretch(1)
        self.copy_btn = c.button('复制配置', self._copy_snippet, role='soft', name='mcpCopyConfigButton')
        copy_row.addWidget(self.copy_btn)
        manual_layout.addLayout(copy_row)
        manual_card.addWidget(self.manual_container)

        body.addStretch(1)

        # Footer: Single clean Exit button
        footer = c.footer(root)
        footer.addStretch(1)
        self.close_btn = c.button('退出', self.accept, role='', name='mcpCloseButton')
        footer.addWidget(self.close_btn)

        # Wire live interactions
        self.readonly_check.toggled.connect(self._on_policy_toggled)
        self.python_exec_check.toggled.connect(self._on_python_exec_toggled)
        self.token_edit.editingFinished.connect(self._on_token_edited)
        self.port_spin.valueChanged.connect(self._on_port_changed)
        self.client_combo.currentIndexChanged.connect(self._sync_manual_to_selected)
        self.manual_client_combo.currentIndexChanged.connect(self._refresh_preview)

        self._load_from_controller()
        c.theme(self)

    def _load_from_controller(self) -> None:
        self._syncing = True
        try:
            settings = self.mcp.current_settings()
            self.port_spin.setValue(int(settings['port']) if settings['port'] >= 1024 else 11451)
            self.readonly_check.setChecked(bool(settings['read_only']))
            self.token_edit.setText(str(settings['auth_token']))
            self.python_exec_check.setChecked(bool(settings.get('allow_python_exec', False)))
        finally:
            self._syncing = False
        self._refresh_status()
        self._refresh_registrar_status()
        self._refresh_preview()

    def _refresh_status(self) -> None:
        snap = self.mcp.status_snapshot()
        running = bool(snap['running'])
        self.port_spin.setEnabled(not running)
        if running:
            mode_text = '仅只读' if snap['readOnly'] else ('可写+脚本' if snap.get('allowPythonExec') else '可写入')
            self.status_badge.setText(f'运行中 · {mode_text}')
            self.status_badge.setProperty('styleRole', 'badge')
            self.toggle_btn.setText('关闭服务')
            self.toggle_btn.setProperty('styleRole', 'soft')
            self.endpoint_hint.setText(f"已启动并自动保存 · 服务地址：{snap['endpointUrl']}")
        else:
            self.status_badge.setText('未开启')
            self.status_badge.setProperty('styleRole', 'pill')
            self.toggle_btn.setText('开启服务')
            self.toggle_btn.setProperty('styleRole', 'primary')
            err = snap.get('lastError') or ''
            self.endpoint_hint.setText(err if err else f'当前未启动（预期端口：{self.port_spin.value()}）')
        for w in (self.status_badge, self.toggle_btn):
            w.style().unpolish(w)
            w.style().polish(w)

    def _apply_to_controller(self, *, enabled: bool) -> bool:
        try:
            self.mcp.apply_settings(
                enabled=enabled,
                port=self.port_spin.value(),
                read_only=self.readonly_check.isChecked(),
                auth_token=self.token_edit.text().strip(),
                allow_python_exec=self.python_exec_check.isChecked(),
                persist=True,
            )
        except Exception as exc:
            QMessageBox.warning(self, 'MCP 服务设置失败', str(exc))
            self._load_from_controller()
            return False
        self._refresh_status()
        self._refresh_preview()
        return True

    def _toggle_service(self) -> None:
        self._apply_to_controller(enabled=not self.mcp.is_running)

    def _on_policy_toggled(self, _checked: bool) -> None:
        if self._syncing:
            return
        if self.readonly_check.isChecked() and self.python_exec_check.isChecked():
            self._syncing = True
            self.python_exec_check.setChecked(False)
            self._syncing = False
        self._apply_to_controller(enabled=self.mcp.is_running)

    def _on_python_exec_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        if checked:
            if self.readonly_check.isChecked():
                self._syncing = True
                self.python_exec_check.setChecked(False)
                self._syncing = False
                QMessageBox.information(self, '需先允许写入', '请先取消勾选「只读安全模式」，再开启高级脚本执行。')
                return
            if not self.token_edit.text().strip():
                self._syncing = True
                self.python_exec_check.setChecked(False)
                self._syncing = False
                QMessageBox.information(self, '需配置访问令牌', '开启高级脚本执行前必须先填写或生成访问令牌，确保本机安全。')
                return
        self._apply_to_controller(enabled=self.mcp.is_running)

    def _on_token_edited(self) -> None:
        if self._syncing:
            return
        if not self.token_edit.text().strip() and self.python_exec_check.isChecked():
            self._syncing = True
            self.python_exec_check.setChecked(False)
            self._syncing = False
        self._apply_to_controller(enabled=self.mcp.is_running)

    def _on_port_changed(self) -> None:
        if self._syncing:
            return
        if not self.mcp.is_running:
            self._apply_to_controller(enabled=False)
        self._refresh_preview()

    def _generate_token(self) -> None:
        self._syncing = True
        self.token_edit.setText(secrets.token_urlsafe(18))
        self._syncing = False
        self._apply_to_controller(enabled=self.mcp.is_running)

    def _clear_token(self) -> None:
        self._syncing = True
        self.token_edit.clear()
        if self.python_exec_check.isChecked():
            self.python_exec_check.setChecked(False)
        self._syncing = False
        self._apply_to_controller(enabled=self.mcp.is_running)

    def _refresh_registrar_status(self) -> None:
        key = self.client_combo.currentData() or 'antigravity'
        statuses = {item['key']: item for item in detect_clients(home_dir=self._home_dir, appdata_dir=self._appdata_dir)}
        info = statuses.get(key)
        if info is None:
            self.registrar_status.setText('')
            return
        state_text = '已注册 lyria（开启服务后即可直连）' if info['registered'] else '尚未注册'
        self.registrar_status.setText(f"状态：{state_text} · 配置文件：{info['path']}")

    def _sync_manual_to_selected(self) -> None:
        self._refresh_registrar_status()
        key = self.client_combo.currentData()
        idx = self.manual_client_combo.findData(key)
        if idx >= 0:
            self.manual_client_combo.setCurrentIndex(idx)

    def _register_selected_client(self) -> None:
        key = self.client_combo.currentData() or 'antigravity'
        endpoint = f'http://127.0.0.1:{self.port_spin.value()}/mcp'
        token = self.token_edit.text().strip()
        try:
            res = register_client(key, endpoint, token, home_dir=self._home_dir, appdata_dir=self._appdata_dir)
        except Exception as exc:
            QMessageBox.warning(self, '注册客户端失败', str(exc))
            return
        self._refresh_registrar_status()
        backup_note = f"（已自动备份原配置）" if res['backup_path'] else ''
        self.registrar_status.setText(f"✓ 已一键写入 {res['path']}{backup_note}，重启或重载客户端后生效。")

    def _unregister_selected_client(self) -> None:
        key = self.client_combo.currentData() or 'antigravity'
        try:
            res = unregister_client(key, home_dir=self._home_dir, appdata_dir=self._appdata_dir)
        except Exception as exc:
            QMessageBox.warning(self, '移除注册失败', str(exc))
            return
        self._refresh_registrar_status()
        self.registrar_status.setText(f"已从 {res['path']} 移除 Lyria 配置。")

    def _toggle_manual_drawer(self) -> None:
        show = not self.manual_container.isVisible()
        self.manual_container.setVisible(show)
        self.manual_client_combo.setVisible(show)
        self.manual_toggle_btn.setText('收起手动配置' if show else '展开手动配置 (高级)')
        if show:
            self._refresh_preview()

    def _refresh_preview(self) -> None:
        client_key = self.manual_client_combo.currentData() or 'generic'
        port = self.port_spin.value()
        token = self.token_edit.text().strip()
        endpoint = f'http://127.0.0.1:{port}/mcp'
        headers = {'Authorization': f'Bearer {token}'} if token else {}
        if client_key == 'codex':
            lines = ['[mcp_servers.lyria]', f'url = {json.dumps(endpoint)}']
            if token:
                lines.append(f'http_headers = {{ Authorization = {json.dumps("Bearer " + token)} }}')
            self.config_preview.setPlainText('\n'.join(lines))
        elif client_key == 'antigravity':
            entry = {'serverUrl': endpoint}
            if headers:
                entry['headers'] = headers
            self.config_preview.setPlainText(json.dumps({'mcpServers': {'lyria': entry}}, ensure_ascii=False, indent=2))
        elif client_key in ('claude_desktop', 'cursor'):
            entry = {'url': endpoint}
            if headers:
                entry['headers'] = headers
            self.config_preview.setPlainText(json.dumps({'mcpServers': {'lyria': entry}}, ensure_ascii=False, indent=2))
        else:
            snippet = {'transport': 'streamable-http', 'url': endpoint, **({'headers': headers} if headers else {})}
            self.config_preview.setPlainText(json.dumps(snippet, ensure_ascii=False, indent=2))

    def _copy_snippet(self) -> None:
        QApplication.clipboard().setText(self.config_preview.toPlainText())
        self.endpoint_hint.setText('✓ 已复制手动配置到剪贴板。')


def show_mcp_dialog(bridge) -> int:
    """Open the MCP service settings window."""
    dlg = McpSettingsDialog(bridge)
    return dlg.exec()
