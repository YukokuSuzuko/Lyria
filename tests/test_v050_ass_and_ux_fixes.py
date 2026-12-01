"""Comprehensive verification suite for Lyria 0.5.0 ASS/libass integration, UX fixes, and 26-tool MCP."""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import time
import tomllib
import urllib.error
import urllib.request

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import QUrl
from PySide6.QtGui import QImage, QPainter
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication, QDialog, QPushButton

from desktop_qt import style_dialog
from desktop_qt.ass_overlay import AssSubtitleOverlay
from desktop_qt.controller import Bridge
from desktop_qt.font_preview_widget import (
    FontPreviewWidget,
    _windows_vertical_capable_fonts,
)
from desktop_qt.mcp_client_registrar import (
    detect_clients,
    register_client,
    unregister_client,
)
from lyricsync import styles
from lyricsync.export import render_project_ass
from lyricsync.model import Lyric, Mapping, Project, Translation
from lyricsync.vision import Track, refine_track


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


def _rpc(endpoint: str, payload: dict, token: str = "") -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(endpoint, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def _call_tool(qt_app: QApplication, endpoint: str, name: str, arguments: dict | None = None, *, token: str = "") -> tuple[dict, dict]:
    import threading

    holder: dict = {}

    def _run():
        holder["status"], holder["body"] = _rpc(
            endpoint,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments or {}},
            },
            token=token,
        )

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5.0
    while thread.is_alive() and time.monotonic() < deadline:
        qt_app.processEvents()
        time.sleep(0.01)
    thread.join(timeout=1.0)
    assert holder["status"] == 200
    result = holder["body"]["result"]
    parsed = result.get("structuredContent") or json.loads(result["content"][0]["text"])
    return result, parsed


def test_ui_labels_vertical_fonts_and_vision_refinement(qt_app: QApplication, tmp_path: Path):
    # 1. Unified '默认样式' label in OcrRegionCards.qml (no '工程主样式' / '原始样式')
    cards_qml = (ROOT / "desktop_qt" / "qml" / "OcrRegionCards.qml").read_text(encoding="utf-8")
    assert "默认样式" in cards_qml
    assert "工程主样式" not in cards_qml
    assert "原始样式" not in cards_qml

    # 2. Windows vertical font detection & FontPreviewWidget '仅看支持竖排' filter
    if os.name == "nt":
        vert_fonts = _windows_vertical_capable_fonts()
        assert isinstance(vert_fonts, set) and len(vert_fonts) > 0

    widget = FontPreviewWidget(storage_dir=tmp_path)
    assert widget.include_vertical.text() == "仅看支持竖排"
    sample_entries = [
        {"family": "VertFontDemo", "vertical_alias": False, "vertical_capable": True, "zh": True, "ja": True},
        {"family": "@VertFontDemo", "vertical_alias": True, "vertical_capable": True, "zh": True, "ja": True},
        {"family": "PlainFontDemo", "vertical_alias": False, "vertical_capable": False, "zh": True, "ja": False},
    ]
    widget._inventory = sample_entries
    widget.include_vertical.setChecked(False)
    widget._apply_filter()
    names_all = [row["family"] for row in widget.model._items]
    assert names_all == ["PlainFontDemo", "VertFontDemo"]

    widget.include_vertical.setChecked(True)
    widget._apply_filter()
    names_vert = [row["family"] for row in widget.model._items]
    assert names_vert == ["VertFontDemo"]
    widget.close()

    # 3. vision.refine_track recovers exact boundary on silent-background cue change
    import cv2
    import numpy as np
    from lyricsync.vision import edge_mask

    blank = np.zeros((80, 220, 3), dtype=np.uint8)
    txt_img = blank.copy()
    cv2.putText(txt_img, "SUBTITLE", (16, 52), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
    box = [8, 12, 210, 66]
    tmpl = edge_mask(txt_img[box[1] - 2:box[3] + 2, box[0] - 2:box[2] + 2])
    track = Track(
        first=1.30,
        last=2.00,
        box=box,
        texts=["SUBTITLE"],
        confidences=[0.95],
        template=tmpl,
        seed_time=1.30,
        last_ocr=2.00,
        prior_absent=1.00,
        next_absent=2.30,
    )

    class _MockVideo:
        info = {"fps": 30.0, "duration": 4.0}

        def frames(self, a, b, cancel):
            stamps = [round(i / 30.0, 6) for i in range(0, 121)]
            for s in stamps:
                if a - 1e-6 <= s <= b + 1e-6:
                    yield (s, txt_img if 1.03 <= s <= 2.02 else blank)

    first, last, _brackets, _notes = refine_track(_MockVideo(), track, 0.30, 0.55, lambda: False)
    assert abs(first - 1.033333) < 0.04
    assert abs(last - 2.033333) < 0.04


def test_timeline_review_order_sync_and_overlap_highlight(qt_app: QApplication, tmp_path: Path):
    bridge = Bridge(storage_dir=tmp_path)
    try:
        # Deliberately append earlier cue AFTER later cue in raw mappings
        project = Project(
            video={"path": "", "duration": 10.0, "width": 1920, "height": 1080, "fps": 30.0},
            lyrics=[
                Lyric("l1", "Later first", start=2.0, end=4.0),
                Lyric("l2", "Overlap partner", start=2.5, end=3.5),
                Lyric("l0", "Early inserted at end", start=0.5, end=1.2),
            ],
            translations=[
                Translation("t1", "后半主句"),
                Translation("t2", "双轨重叠句"),
                Translation("t0", "第1句·时间最早"),
            ],
            mappings=[
                Mapping("c-late", ["t1"], ["l1"], start=2.0, end=4.0),
                Mapping("c-over", ["t2"], ["l2"], start=2.5, end=3.5),
                Mapping("c-early", ["t0"], ["l0"], start=0.5, end=1.2),
            ],
        )
        bridge.document.project = project
        bridge._rebuild_preview()
        bridge._refresh()

        cue_ids_list = [row["id"] for row in bridge.model.items]
        cue_ids_timeline = [row["id"] for row in bridge.timeline_model.items]
        assert cue_ids_list == ["c-early", "c-late", "c-over"]
        assert cue_ids_timeline == cue_ids_list

        # Seek inside overlap region and check both cue IDs light up in media.activeCueIds
        bridge.media_controller.open_virtual(10.0)
        bridge.media_controller.seek(280)
        qt_app.processEvents()
        active_ids = bridge.media["activeCueIds"]
        assert "c-late" in active_ids and "c-over" in active_ids

        # FrameTimeline.qml exposes independent secondary playheadActive highlight
        ft_qml = (ROOT / "desktop_qt" / "qml" / "FrameTimeline.qml").read_text(encoding="utf-8")
        assert "playheadActive" in ft_qml
        assert "playheadActiveAccent_" in ft_qml
    finally:
        bridge.shutdown()


def test_ass_23_field_styles_effects_and_libass_overlay_render(qt_app: QApplication, tmp_path: Path, monkeypatch):
    # 1. Validate 23-field ASS style extensions + cue_ass_effects in render_project_ass
    profiles = styles.validate_profiles({
        "lead": {
            "name": "主唱 ASS 样式",
            "style": {"font": "Microsoft YaHei", "size": 56, "color": "#FFE0F2", "bold": True, "italic": False},
            "ass": {
                "outline_colour": "&H00201030",
                "back_colour": "&H80000000",
                "underline": True,
                "scale_x": 105.0,
                "outline": 3.0,
                "shadow": 1.5,
                "angle": 5.0,
                "alignment": 8,
                "margin_v": 28,
            },
        }
    })
    project = Project(
        video={"path": "", "duration": 8.0, "width": 1280, "height": 720, "fps": 30.0},
        lyrics=[
            Lyric("l1", "Fade lyric", start=1.0, end=3.0),
            Lyric("l2", "Explicit pos lyric", start=3.5, end=5.5),
        ],
        translations=[
            Translation("t1", "测试淡入淡出"),
            Translation("t2", "自定义坐标不覆盖"),
        ],
        mappings=[
            Mapping("c1", ["t1"], ["l1"], start=1.0, end=3.0, style_id="lead"),
            Mapping("c2", ["t2"], ["l2"], start=3.5, end=5.5, style_id="lead"),
        ],
        settings={
            "subtitle_styles": profiles,
            "current_subtitle_style": "lead",
            "cue_ass_effects": {
                "c1": {"prefix_tags": r"{\fad(200,200)}", "layer": 2, "effect": "fx-fade"},
                "c2": {"prefix_tags": r"{\pos(640,120)\frz10}", "layer": 1, "effect": ""},
            },
        },
    )
    ass_text = render_project_ass(project)
    assert "Dialogue: 2," in ass_text
    assert ",fx-fade," in ass_text
    assert r"\fad(200,200)" in ass_text
    # Explicit \pos(...) in c2 must NOT receive a duplicate \pos(...)
    c2_line = next(line for line in ass_text.splitlines() if "自定义坐标不覆盖" in line)
    assert c2_line.count(r"\pos(") == 1

    # 2. AssSubtitleOverlay paints non-empty RGBA pixels directly via libass
    overlay = AssSubtitleOverlay()
    assert overlay.available is True
    overlay.setWidth(640)
    overlay.setHeight(360)
    overlay.renderWidth = 1280
    overlay.renderHeight = 720
    overlay.scriptText = ass_text
    overlay.timestampMs = 1500
    canvas = QImage(640, 360, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(0)
    painter = QPainter(canvas)
    overlay.paint(painter)
    painter.end()
    assert overlay.paintedFrames == 1
    raw = bytes(canvas.constBits())
    assert any(raw), "libass overlay should paint non-zero subtitle pixels"

    # 3. PreviewPanel.qml compiles with AssSubtitleOverlay and Bridge exposes previewAssText & libassPreview
    engine = QQmlApplicationEngine()
    comp = QQmlComponent(engine, QUrl.fromLocalFile(str(ROOT / "desktop_qt" / "qml" / "PreviewPanel.qml")))
    assert comp.status() == QQmlComponent.Status.Ready, comp.errorString()
    pp_qml = (ROOT / "desktop_qt" / "qml" / "PreviewPanel.qml").read_text(encoding="utf-8")
    assert 'objectName: "assSubtitleOverlay"' in pp_qml

    bridge = Bridge(storage_dir=tmp_path)
    try:
        bridge.document.project = project
        bridge._rebuild_preview()
        bridge._refresh()
        bridge._begin_layout()
        deadline = time.monotonic() + 5.0
        while bridge._layout_running and time.monotonic() < deadline:
            qt_app.processEvents()
            time.sleep(0.01)
        qt_app.processEvents()
        assert bridge.media["previewAssText"].startswith("[Script Info]")
        bridge._settings({"key": "libassPreview", "value": False})
        assert bridge.state["settings"]["libassPreview"] is False
        assert bridge.media["previewAssText"] == ""
        bridge._settings({"key": "libassPreview", "value": True})
        assert bridge.state["settings"]["libassPreview"] is True
        bridge._begin_layout()
        deadline = time.monotonic() + 5.0
        while bridge._layout_running and time.monotonic() < deadline:
            qt_app.processEvents()
            time.sleep(0.01)
        qt_app.processEvents()
        assert bridge.media["previewAssText"].startswith("[Script Info]")
    finally:
        bridge.shutdown()

    # 4. style_dialog.edit_style preserves & returns ASS advanced parameters
    captured = {}

    def _fake_exec(dlg_self):
        toggle = dlg_self.findChild(object, "assAdvancedToggle")
        outline_spin = dlg_self.findChild(object, "assOutlineWidth")
        assert toggle is not None and outline_spin is not None
        toggle.setChecked(True)
        outline_spin.setValue(4.5)
        ok_btn = next(b for b in dlg_self.findChildren(QPushButton) if b.text() == "确定")
        ok_btn.click()
        captured["result"] = dlg_self
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", _fake_exec)
    edited = style_dialog.edit_style(None, profiles["lead"])
    assert edited is not None
    assert edited["ass"]["outline"] == pytest.approx(4.5)


def test_mcp_client_registrar_backup_merge_and_unregister(tmp_path: Path):
    home = tmp_path / "home"
    appdata = tmp_path / "appdata"
    home.mkdir()
    appdata.mkdir()

    # Seed pre-existing Codex TOML & Cursor JSON to ensure non-destructive merge + .lyria.bak
    codex_cfg = home / ".codex" / "config.toml"
    codex_cfg.parent.mkdir(parents=True)
    codex_cfg.write_text('model = "gpt-5"\n\n[mcp_servers.other]\nurl = "http://127.0.0.1:9999/mcp"\n', encoding="utf-8")

    cursor_cfg = home / ".cursor" / "mcp.json"
    cursor_cfg.parent.mkdir(parents=True)
    cursor_cfg.write_text(json.dumps({"mcpServers": {"keepme": {"url": "http://localhost:8888"}}}), encoding="utf-8")

    for client in ("antigravity", "codex", "cursor", "claude_desktop"):
        res = register_client(
            client,
            "http://127.0.0.1:11451/mcp",
            token="tok-123",
            home_dir=home,
            appdata_dir=appdata,
        )
        assert res["registered"] is True
        assert Path(res["path"]).is_file()

    assert (home / ".codex" / "config.toml.lyria.bak").is_file()
    parsed_toml = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
    assert parsed_toml["model"] == "gpt-5"
    assert "other" in parsed_toml["mcp_servers"]
    assert parsed_toml["mcp_servers"]["lyria"]["url"] == "http://127.0.0.1:11451/mcp"
    assert parsed_toml["mcp_servers"]["lyria"]["http_headers"]["Authorization"] == "Bearer tok-123"

    parsed_cursor = json.loads(cursor_cfg.read_text(encoding="utf-8"))
    assert "keepme" in parsed_cursor["mcpServers"]
    assert parsed_cursor["mcpServers"]["lyria"]["url"] == "http://127.0.0.1:11451/mcp"

    statuses = {row["key"]: row for row in detect_clients(home_dir=home, appdata_dir=appdata)}
    assert all(statuses[c]["registered"] is True for c in statuses)

    unreg = unregister_client("codex", home_dir=home, appdata_dir=appdata)
    assert unreg["registered"] is False
    parsed_toml_after = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
    assert "other" in parsed_toml_after["mcp_servers"]
    assert "lyria" not in parsed_toml_after["mcp_servers"]


def test_mcp_26_tools_settings_styles_effects_frames_and_python_exec(qt_app: QApplication, tmp_path: Path):
    port = _free_tcp_port()
    bridge = Bridge(storage_dir=tmp_path)
    try:
        project = Project(
            video={"path": "", "duration": 20.0, "width": 1920, "height": 1080, "fps": 30.0},
            lyrics=[
                Lyric("l1", "Line 1", start=1.0, end=2.0),
                Lyric("l2", "Line 2", start=3.0, end=4.0),
            ],
            translations=[
                Translation("t1", "第一句"),
                Translation("t2", "第二句"),
            ],
            mappings=[
                Mapping("cue-1", ["t1"], ["l1"], start=1.0, end=2.0),
                Mapping("cue-2", ["t2"], ["l2"], start=3.0, end=4.0),
            ],
        )
        bridge.document.project = project
        bridge.media_controller.open_virtual(20.0)
        bridge._refresh()

        snap = bridge._mcp_bridge.apply_settings(
            enabled=True,
            port=port,
            read_only=False,
            auth_token="exec-secret",
            allow_python_exec=False,
            persist=False,
        )
        endpoint = snap["endpoint_url"]

        # 1. lyria_get_settings + lyria_update_settings (move to top 12-o'clock position & undo)
        r_get, settings_before = _call_tool(qt_app, endpoint, "lyria_get_settings", token="exec-secret")
        assert not r_get.get("isError")
        assert settings_before["libass_preview"] is True

        r_upd, upd_data = _call_tool(
            qt_app,
            endpoint,
            "lyria_update_settings",
            {"subtitle_position": "top", "subtitle_alignment": 8, "subtitle_height_percent": 6},
            token="exec-secret",
        )
        assert not r_upd.get("isError")
        assert upd_data["subtitle_position"] == "top"
        assert upd_data["subtitle_alignment"] == 8
        assert bridge.document.project.settings["subtitle_position"] == "top"

        # 2. lyria_upsert_style + lyria_set_cue_style_overrides (font size = 88)
        r_style, style_data = _call_tool(
            qt_app,
            endpoint,
            "lyria_upsert_style",
            {"name": "顶部大字", "size": 72, "outline": 3.5, "shadow": 1.0, "set_current": True},
            token="exec-secret",
        )
        assert not r_style.get("isError")
        assert style_data["style_id"] in bridge.document.project.settings["subtitle_styles"]

        r_ov, ov_data = _call_tool(
            qt_app,
            endpoint,
            "lyria_set_cue_style_overrides",
            {"cue_ids": ["cue-1", "cue-2"], "font": "SimHei", "size": 88},
            token="exec-secret",
        )
        assert not r_ov.get("isError")
        assert ov_data["cue_ids"] == ["cue-1", "cue-2"]
        assert bridge._row("cue-1").style_overrides["size"] == 88
        assert bridge._row("cue-2").style_overrides["font"] == "SimHei"

        # 3. lyria_set_cue_ass_effects
        r_fx, fx_data = _call_tool(
            qt_app,
            endpoint,
            "lyria_set_cue_ass_effects",
            {"cue_ids": ["cue-1"], "prefix_tags": r"{\fad(120,120)}", "layer": 3, "effect": "fx-test"},
            token="exec-secret",
        )
        assert not r_fx.get("isError")
        assert fx_data["cue_ids"] == ["cue-1"]
        assert bridge.document.project.settings["cue_ass_effects"]["cue-1"]["layer"] == 3

        # 4. Frame-exact lyria_add_cue & lyria_update_cue_time + ordered list_cues
        r_add, add_data = _call_tool(
            qt_app,
            endpoint,
            "lyria_add_cue",
            {"text": "精确帧插入句", "start_frame": 16, "end_frame": 25},
            token="exec-secret",
        )
        assert not r_add.get("isError")
        frame_cue = add_data["cue_id"]
        assert bridge._row(frame_cue).start == pytest.approx(15 / 100.0, abs=0.05)
        _, listed = _call_tool(qt_app, endpoint, "lyria_list_cues", {}, token="exec-secret")
        assert listed["cues"][0]["cue_id"] == frame_cue

        # 5. lyria_run_app_command
        r_cmd, _ = _call_tool(
            qt_app,
            endpoint,
            "lyria_run_app_command",
            {"command": "stage.set", "payload": {"stage": "review"}},
            token="exec-secret",
        )
        assert not r_cmd.get("isError")

        # 6. lyria_execute_python 3-guard enforcement & rollback on exception
        r_py_deny, py_deny = _call_tool(
            qt_app,
            endpoint,
            "lyria_execute_python",
            {"code": "result = 1 + 1"},
            token="exec-secret",
        )
        assert r_py_deny.get("isError") is True
        assert py_deny["code"] == "PYTHON_EXEC_DISABLED"

        bridge._mcp_bridge.apply_settings(
            enabled=True,
            port=port,
            read_only=False,
            auth_token="exec-secret",
            allow_python_exec=True,
            persist=False,
        )
        r_py_err, py_err = _call_tool(
            qt_app,
            endpoint,
            "lyria_execute_python",
            {"code": "project.mappings[0].text_override = 'SHOULD_ROLLBACK'\n_ = 1 / 0"},
            token="exec-secret",
        )
        assert r_py_err.get("isError") is True
        assert py_err["code"] == "PYTHON_EXEC_ERROR"
        assert all(m.text_override != "SHOULD_ROLLBACK" for m in bridge.document.project.mappings)

        r_py_ok, py_ok = _call_tool(
            qt_app,
            endpoint,
            "lyria_execute_python",
            {"code": "project.mappings[-1].text_override = 'PYTHON_OK'\nresult = len(project.mappings)"},
            token="exec-secret",
        )
        assert not r_py_ok.get("isError")
        assert py_ok["result"] == 3
        assert bridge.document.project.mappings[-1].text_override == "PYTHON_OK"
    finally:
        bridge.shutdown()
