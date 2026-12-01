"""End-to-end integration tests for Qt main-thread MCP bridge, settings UI, and QML hooks."""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import QUrl
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication

from desktop_qt.controller import Bridge
from desktop_qt.mcp_dialog import McpSettingsDialog
from lyricsync.model import Lyric, Mapping, Project, Translation, Visual


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def qt_app():
    QQuickStyle.setStyle("Basic")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _seed_project(bridge: Bridge) -> None:
    project = Project(
        video={"path": "", "duration": 30.0, "width": 1920, "height": 1080, "fps": 30.0},
        lyrics=[
            Lyric("l1", "First line lyric", start=1.0, end=3.0),
            Lyric("l2", "Second line lyric", start=3.5, end=5.5),
        ],
        translations=[
            Translation("t1", "第一句歌词翻译"),
            Translation("t2", "第二句歌词非常长需要被拆分成两句来测试切分功能"),
        ],
        visuals=[
            Visual("v1", "First", 1.0, 3.0, [0, 0, 100, 30], 0.98, 3),
        ],
        mappings=[
            Mapping(
                id="cue-1",
                translation_ids=["t1"],
                lyric_ids=["l1"],
                visual_ids=["v1"],
                start=1.0,
                end=3.0,
                speaker_name="主唱",
            ),
            Mapping(
                id="cue-2",
                translation_ids=["t2"],
                lyric_ids=["l2"],
                start=3.5,
                end=5.5,
                confirmed=True,
                locked=True,
            ),
            Mapping(
                id="cue-3",
                translation_ids=[],
                text_override="待定台词",
                start=None,
                end=None,
            ),
        ],
    )
    assert bridge.document.replace_project(project, touch=False)
    bridge.editor.project = bridge.document.project
    bridge.selected = "cue-1"
    bridge._refresh()


def _mcp_http(app: QApplication, url: str, body: dict | None, *, token: str = "", timeout: float = 8.0):
    holder: dict = {}
    done = threading.Event()

    def worker():
        try:
            data = b"" if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers = {
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json; charset=utf-8",
            }
            if token:
                headers["Authorization"] = f"Bearer {token}"
            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                holder["status"] = resp.status
                holder["json"] = json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            holder["status"] = exc.code
            try:
                holder["json"] = json.loads(raw)
            except Exception:
                holder["json"] = {"raw": raw}
        except Exception as exc:
            holder["error"] = exc
        finally:
            done.set()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    deadline = time.monotonic() + timeout
    while not done.is_set() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert done.is_set(), f"Timed out waiting for HTTP MCP response from {url}"
    if "error" in holder:
        raise holder["error"]
    return holder["status"], holder["json"]


def _call_tool(app: QApplication, url: str, name: str, arguments: dict | None = None, *, token: str = "", rpc_id: int = 1):
    payload = {
        "jsonrpc": "2.0",
        "id": rpc_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}},
    }
    status, rpc = _mcp_http(app, url, payload, token=token)
    assert status == 200
    result = rpc.get("result", {})
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        parsed = structured
    else:
        content = result.get("content", [])
        text = content[0].get("text", "") if content else ""
        try:
            parsed = json.loads(text) if text else result
        except json.JSONDecodeError:
            parsed = {"raw": text}
    return result, parsed


def test_qt_mcp_bridge_disabled_by_default(qt_app: QApplication, tmp_path: Path):
    bridge = Bridge(storage_dir=tmp_path)
    try:
        assert bridge._mcp_bridge.is_running is False
        assert bridge.state["mcp"]["running"] is False
        assert bridge.state["mcp"]["port"] == 11451
        assert bridge.state["mcp"]["label"] == "MCP 未开启"
    finally:
        bridge.shutdown()


def test_qt_mcp_bridge_all_tools_auth_locks_and_undo(qt_app: QApplication, tmp_path: Path):
    bridge = Bridge(storage_dir=tmp_path)
    try:
        _seed_project(bridge)
        snap = bridge._mcp_bridge.apply_settings(
            enabled=True,
            port=0,
            read_only=True,
            auth_token="lyria-secret-token",
            persist=False,
        )
        endpoint = snap["endpoint_url"]
        port = snap["bound_port"]
        assert port > 0
        assert bridge.state["mcp"]["running"] is True
        assert bridge.state["mcp"]["readOnly"] is True

        # Auth guard check
        unauth_status, _ = _mcp_http(
            qt_app,
            endpoint,
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            token="",
        )
        assert unauth_status == 401

        bad_status, _ = _mcp_http(
            qt_app,
            endpoint,
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            token="wrong",
        )
        assert bad_status == 401

        status, listed = _mcp_http(
            qt_app,
            endpoint,
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
            token="lyria-secret-token",
        )
        assert status == 200
        assert len(listed["result"]["tools"]) == 33

        # 9 read-only tools
        res, summary = _call_tool(qt_app, endpoint, "lyria_get_project_summary", {}, token="lyria-secret-token")
        assert not res.get("isError")
        assert summary["counts"]["total_cues"] == 3
        assert summary["counts"]["untimed_cues"] == 1

        _, listed_cues = _call_tool(qt_app, endpoint, "lyria_list_cues", {"filter": "untimed"}, token="lyria-secret-token")
        assert listed_cues["total"] == 1
        assert listed_cues["cues"][0]["cue_id"] == "cue-3"

        _, cue_detail = _call_tool(qt_app, endpoint, "lyria_get_cue", {"cue_id": "cue-1"}, token="lyria-secret-token")
        assert cue_detail["text"] == "第一句歌词翻译"
        assert cue_detail["speaker_name"] == "主唱"
        assert len(cue_detail["visual_records"]) == 1

        _, search_res = _call_tool(qt_app, endpoint, "lyria_search_cues", {"query": "拆分", "regex": False}, token="lyria-secret-token")
        assert [c["cue_id"] for c in search_res["cues"]] == ["cue-2"]

        _, issues_res = _call_tool(qt_app, endpoint, "lyria_check_issues", {"max_chars_per_line": 12}, token="lyria-secret-token")
        issue_types = {item["type"] for item in issues_res["issues"]}
        assert "untimed" in issue_types
        assert "line_too_long" in issue_types

        _, styles_res = _call_tool(qt_app, endpoint, "lyria_list_speakers_and_styles", {}, token="lyria-secret-token")
        assert any(s["name"] == "主唱" for s in styles_res["speakers"])
        assert len(styles_res["styles"]) >= 1

        _, play_res = _call_tool(qt_app, endpoint, "lyria_get_playback_state", {}, token="lyria-secret-token")
        assert play_res["selected_cue_id"] == "cue-1"

        _, hist_res = _call_tool(qt_app, endpoint, "lyria_get_history_summary", {}, token="lyria-secret-token")
        assert hist_res["can_undo"] is False

        _, srt_res = _call_tool(qt_app, endpoint, "lyria_preview_export", {"format": "srt", "bilingual": True, "include_draft": True}, token="lyria-secret-token")
        assert "第一句歌词翻译" in srt_res["preview"]
        assert "First line lyric" in srt_res["preview"]

        _, ass_res = _call_tool(qt_app, endpoint, "lyria_preview_export", {"format": "ass", "include_draft": True}, token="lyria-secret-token")
        assert "[Events]" in ass_res["preview"]

        # Read-only policy blocks writes
        ro_res, ro_err = _call_tool(
            qt_app,
            endpoint,
            "lyria_update_cue_text",
            {"cue_id": "cue-1", "text": "不应写入"},
            token="lyria-secret-token",
        )
        assert ro_res.get("isError") is True
        assert ro_err["code"] == "READ_ONLY_MODE"

        # Hot policy switch: allow writes and clear token without restarting port
        snap2 = bridge._mcp_bridge.apply_settings(
            enabled=True,
            port=port,
            read_only=False,
            auth_token="",
            persist=False,
        )
        assert snap2["bound_port"] == port
        assert bridge.state["mcp"]["readOnly"] is False

        # 1. update_cue_text
        r1, d1 = _call_tool(qt_app, endpoint, "lyria_update_cue_text", {"cue_id": "cue-1", "text": "修改后的第一句"})
        assert not r1.get("isError")
        assert d1["text"] == "修改后的第一句"

        # 2. update_cue_time on cue-3
        r2, d2 = _call_tool(qt_app, endpoint, "lyria_update_cue_time", {"cue_id": "cue-3", "start": 6.0, "end": 8.5})
        assert not r2.get("isError")
        assert d2["start"] == pytest.approx(6.0)
        assert d2["end"] == pytest.approx(8.5)

        # 3. set_cue_lock + lock guard
        r3, _ = _call_tool(qt_app, endpoint, "lyria_set_cue_lock", {"cue_ids": ["cue-2"], "locked": True})
        assert not r3.get("isError")
        assert "cue-2" in bridge.document.project.settings["manual_locked_ids"]

        locked_res, locked_err = _call_tool(
            qt_app,
            endpoint,
            "lyria_update_cue_text",
            {"cue_id": "cue-2", "text": "试图改锁定句"},
        )
        assert locked_res.get("isError") is True
        assert locked_err["code"] == "LOCKED_CUE"

        # 4. Atomic batch rejection when any cue is locked (cue-1 must stay unmodified!)
        batch_fail_res, batch_fail_err = _call_tool(
            qt_app,
            endpoint,
            "lyria_batch_update_cues",
            {
                "edits": [
                    {"cue_id": "cue-1", "text": "原子回滚验证"},
                    {"cue_id": "cue-2", "text": "触碰锁定句"},
                ]
            },
        )
        assert batch_fail_res.get("isError") is True
        assert batch_fail_err["code"] == "LOCKED_CUE"
        assert bridge._row("cue-1").text_override == "修改后的第一句"

        # 5. Atomic batch update creates a single undo step
        undo_before = len(bridge.history.undo_stack)
        batch_ok_res, batch_ok = _call_tool(
            qt_app,
            endpoint,
            "lyria_batch_update_cues",
            {
                "history_label": "AI 批量润色",
                "edits": [
                    {"cue_id": "cue-1", "text": "批量一"},
                    {"cue_id": "cue-3", "text": "批量三"},
                ],
            },
        )
        assert not batch_ok_res.get("isError")
        assert batch_ok["updated_count"] == 2
        assert len(bridge.history.undo_stack) == undo_before + 1

        # 6. Single-step undo reverts both edits, redo restores both
        _, undo_res = _call_tool(qt_app, endpoint, "lyria_undo_or_redo", {"action": "undo", "steps": 1})
        assert undo_res["completed_steps"] == 1
        assert bridge._row("cue-1").text_override == "修改后的第一句"
        assert bridge._row("cue-3").text_override == "待定台词"

        _, redo_res = _call_tool(qt_app, endpoint, "lyria_undo_or_redo", {"action": "redo", "steps": 1})
        assert redo_res["completed_steps"] == 1
        assert bridge._row("cue-1").text_override == "批量一"
        assert bridge._row("cue-3").text_override == "批量三"

        # 7. confirm_cues
        conf_res, conf_data = _call_tool(qt_app, endpoint, "lyria_confirm_cues", {"cue_ids": ["cue-1", "cue-3"], "confirmed": True})
        assert not conf_res.get("isError")
        assert conf_data["confirmed"] is True
        assert bridge._row("cue-1").confirmed is True

        # 8. assign_speaker_or_style
        default_style_id = styles_res["current_style_id"]
        sp_res, sp_data = _call_tool(
            qt_app,
            endpoint,
            "lyria_assign_speaker_or_style",
            {"cue_ids": ["cue-3"], "speaker_id": "和声", "style_name": default_style_id},
        )
        assert not sp_res.get("isError")
        assert sp_data["speaker_name"] == "和声"
        assert bridge._row("cue-3").speaker_name == "和声"

        # 9. add_cue -> split -> merge -> delete
        add_res, added = _call_tool(
            qt_app,
            endpoint,
            "lyria_add_cue",
            {"text": "新增前句新增后句", "after_cue_id": "cue-3", "start": 9.0, "end": 12.0},
        )
        assert not add_res.get("isError")
        new_id = added["cue_id"]

        split_res, split_data = _call_tool(
            qt_app,
            endpoint,
            "lyria_split_or_merge_cues",
            {"action": "split", "cue_ids": [new_id], "split_char_index": 4, "split_time": 10.5},
        )
        assert not split_res.get("isError")
        split_ids = split_data["new_cue_ids"]
        assert len(split_ids) == 2

        merge_res, merge_data = _call_tool(
            qt_app,
            endpoint,
            "lyria_split_or_merge_cues",
            {"action": "merge", "cue_ids": split_ids},
        )
        assert not merge_res.get("isError")
        merged_id = merge_data["merged_cue_id"]

        del_res, _ = _call_tool(
            qt_app,
            endpoint,
            "lyria_split_or_merge_cues",
            {"action": "delete", "cue_ids": [merged_id]},
        )
        assert not del_res.get("isError")

        # 10. seek_and_select
        sel_res, sel_data = _call_tool(qt_app, endpoint, "lyria_seek_and_select", {"cue_id": "cue-3"})
        assert not sel_res.get("isError")
        assert sel_data["selected_cue_id"] == "cue-3"
        assert bridge.selected == "cue-3"
    finally:
        bridge.shutdown()


def test_mcp_dialog_persistence_autostart_and_qml_hooks(qt_app: QApplication, tmp_path: Path):
    free_port = _free_tcp_port()
    fake_home = tmp_path / "home"
    fake_appdata = tmp_path / "appdata"
    fake_home.mkdir()
    fake_appdata.mkdir()
    bridge = Bridge(storage_dir=tmp_path)
    try:
        dlg = McpSettingsDialog(bridge, home_dir=fake_home, appdata_dir=fake_appdata)
        assert dlg.toggle_btn.text() == "开启服务"
        assert dlg.port_spin.isEnabled() is True

        dlg.port_spin.setValue(free_port)
        dlg.readonly_check.setChecked(False)
        dlg.gen_token_btn.click()
        expected_token = dlg.token_edit.text().strip()
        assert expected_token

        # Expand manual drawer and check snippet generation
        assert dlg.manual_container.isHidden() is True
        dlg.manual_toggle_btn.click()
        assert dlg.manual_container.isHidden() is False
        codex_idx = dlg.manual_client_combo.findData("codex")
        dlg.manual_client_combo.setCurrentIndex(codex_idx)
        assert "[mcp_servers.lyria]" in dlg.config_preview.toPlainText()
        assert f'url = "http://127.0.0.1:{free_port}/mcp"' in dlg.config_preview.toPlainText()
        assert str(free_port) in dlg.config_preview.toPlainText()

        # Immediate one-click toggle starts and persists the service (no Apply button)
        dlg.toggle_btn.click()
        assert dlg.toggle_btn.text() == "关闭服务"
        assert dlg.port_spin.isEnabled() is False
        assert bridge._mcp_bridge.is_running is True
        assert bridge._mcp_bridge.current_settings()["bound_port"] == free_port
        assert (tmp_path / "mcp-settings.json").is_file()

        # One-click client registration into isolated home_dir
        reg_idx = dlg.client_combo.findData("codex")
        dlg.client_combo.setCurrentIndex(reg_idx)
        dlg.register_btn.click()
        codex_toml = (fake_home / ".codex" / "config.toml").read_text(encoding="utf-8")
        assert "[mcp_servers.lyria]" in codex_toml
        assert f'url = "http://127.0.0.1:{free_port}/mcp"' in codex_toml

        dlg.close_btn.click()
    finally:
        bridge.shutdown()

    # Wait briefly to verify port was released cleanly after shutdown
    time.sleep(0.05)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        assert probe.connect_ex(("127.0.0.1", free_port)) != 0

    # New Bridge in the same storage_dir must autostart with saved settings
    bridge2 = Bridge(storage_dir=tmp_path)
    try:
        assert bridge2._mcp_bridge.is_running is True
        assert bridge2.state["mcp"]["port"] == free_port
        assert bridge2.state["mcp"]["readOnly"] is False
        assert bridge2.state["mcp"]["hasToken"] is True
    finally:
        bridge2.shutdown()

    # Verify QML compiles cleanly and exposes settingsMcpAction + mcpStatusBadge
    engine = QQmlApplicationEngine()
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(ROOT / "desktop_qt" / "qml" / "Main.qml")))
    assert component.status() == QQmlComponent.Status.Ready, component.errorString()
    qml_text = (ROOT / "desktop_qt" / "qml" / "Main.qml").read_text(encoding="utf-8")
    assert 'objectName: "mcpStatusBadge"' in qml_text
    assert 'objectName: "settingsMcpAction"' in qml_text
