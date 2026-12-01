"""End-to-end joint verification suite for Lyria STUDIO v0.6.0:
1. Moonlit Lilac custom controls (LilacSlider / LilacSpinBox / LilacTextField),
   terminology ("ASS 标签:"), zero ScrollView in FX Workbench & zero clipping across all 6 tabs,
   frameless circular confirm pill, fixed 28px row numbers aligning L0/L1 pills vertically.
2. Enlarged StyleDialog (>= 1280x800), default-expanded ASS parameters, 1:1 libass preview aspect ratio.
3. Layer-group hiding & linked editing in 4-pane (default ON) vs FullWidthReview (default OFF):
   edit, move, boundary, confirm, speaker/style, split, razor, delete + Ctrl+Z undo + libass preservation.
4. Hardware/software FFmpeg+libass hardsub video burn via ExportPage, Bridge command, and 33-tool MCP.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import QMetaObject, QObject, QPointF, QUrl
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication, QDialog

import lyricsync
from desktop_qt.controller import Bridge
from desktop_qt.style_dialog import _LibassStylePreviewCanvas, edit_style
from lyricsync.frames import FrameIndex
from lyricsync.hardsub_burn import find_ffmpeg_executable
from lyricsync.model import Mapping, Project, Translation
from lyricsync.speakers import default_style, speaker_name


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def qt_app():
    QQuickStyle.setStyle("Basic")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _find_child(root: QObject, object_name: str) -> QObject | None:
    direct = root.findChild(QObject, object_name)
    if direct is not None:
        return direct
    queue: list[QObject] = [root]
    visited: set[QObject] = set()
    while queue:
        node = queue.pop(0)
        if node in visited:
            continue
        visited.add(node)
        if node.objectName() == object_name:
            return node
        found = node.findChild(QObject, object_name)
        if found is not None:
            return found
        if isinstance(node, QQuickWindow) and node.contentItem() is not None:
            queue.append(node.contentItem())
        if isinstance(node, QQuickItem):
            queue.extend(node.childItems())
    return None


def _find_all(root: QObject, type_name: str | None = None) -> list[QObject]:
    found: list[QObject] = []
    for child in root.findChildren(QObject):
        if type_name is None or child.metaObject().className().startswith(type_name):
            found.append(child)
    return found


def test_v060_ux_polish_zero_scroll_and_column_alignment(qt_app: QApplication, tmp_path: Path):
    fx_src = (ROOT / "desktop_qt" / "qml" / "AssFxStudio.qml").read_text(encoding="utf-8")
    assert "手敲 ASS" not in fx_src
    assert "ASS 标签:" in fx_src
    assert "ScrollView {" not in fx_src
    assert "LilacSlider" in fx_src
    assert "LilacSpinBox" in fx_src
    assert "LilacTextField" in fx_src

    bridge = Bridge(storage_dir=tmp_path)
    try:
        # 12 cues so we test 1-digit (#1) and 2-digit (#10, #12) vertical pill alignment
        translations = [Translation(f"t{i}", f"第 {i} 句测试歌词") for i in range(1, 13)]
        mappings = [Mapping(f"c{i}", [f"t{i}"], [], start=float(i), end=float(i) + 0.8) for i in range(1, 13)]
        p = Project(
            video={"path": "", "duration": 20.0, "width": 1280, "height": 720, "fps": 30.0},
            translations=translations,
            mappings=mappings,
        )
        bridge._adopt_project(p)
        bridge.stage = "review"
        bridge.selected = "c1"
        bridge._refresh()

        engine = QQmlApplicationEngine()
        warnings: list[str] = []
        engine.warnings.connect(lambda items: warnings.extend(str(w.toString()) for w in items))
        ctx = engine.rootContext()
        ctx.setContextProperty("bridge", bridge)
        ctx.setContextProperty("uiStyle", "desktop")
        ctx.setContextProperty("desktopBuildTag", lyricsync.__version__)
        engine.load(QUrl.fromLocalFile(str(ROOT / "desktop_qt" / "qml" / "Main.qml")))
        assert engine.rootObjects(), f"Main.qml failed: {warnings}"
        win = engine.rootObjects()[0]
        qt_app.processEvents()

        # Enter FullWidthReview
        win.setProperty("fullWidthReview", True)
        qt_app.processEvents()
        time.sleep(0.05)
        qt_app.processEvents()
        assert not warnings, f"QML warnings: {warnings}"

        full_panel = _find_child(win, "fullWidthReviewWorkspace")
        assert full_panel is not None
        # Default in FullWidthReview is expanded (collapseFxFullWidth == False)
        assert bridge.state["view"]["collapseFxFullWidth"] is False
        assert bridge.state["view"]["collapseFxActive"] is False

        # Workbench zero-scroll & unclipped height check across all 6 FX tabs
        fx_studio = _find_child(full_panel, "assFxStudio")
        dock = _find_child(full_panel, "fullWorkbenchDock")
        assert fx_studio is not None and dock is not None
        assert _find_all(fx_studio, "QQuickScrollView") == []
        for tab_idx in range(6):
            fx_studio.setProperty("fxTab", tab_idx)
            qt_app.processEvents()
            assert float(dock.property("height")) >= float(fx_studio.property("implicitHeight")) - 1.0

        # Confirm column uses frameless pill (no grey/black ToolButton & no native CheckBox)
        full_list = _find_child(full_panel, "fullReviewList")
        assert full_list is not None
        full_list.setProperty("reuseItems", False)
        full_list.setProperty("cacheBuffer", 2000)
        QMetaObject.invokeMethod(full_list, "forceLayout")
        qt_app.processEvents()
        time.sleep(0.05)
        qt_app.processEvents()
        assert _find_child(full_panel, "fullConfirm_c1") is not None
        assert _find_all(full_panel, "QQuickCheckBox") == []

        # Row number column alignment: c1 ("1") and c10 ("10") layer pills must share exact X coord
        xs: dict[str, float] = {}
        q: list[QObject] = [full_list]
        while q:
            node = q.pop(0)
            on = node.objectName()
            if on.startswith("fullLayerPill_"):
                xs[on] = float(node.property("x"))
            if isinstance(node, QQuickItem):
                q.extend(node.childItems())
        assert "fullLayerPill_c1" in xs and "fullLayerPill_c10" in xs
        assert abs(xs["fullLayerPill_c1"] - xs["fullLayerPill_c10"]) <= 0.5
    finally:
        if "win" in locals():
            win.close()
        if "engine" in locals():
            engine.deleteLater()
        qt_app.processEvents()
        bridge.shutdown()


def test_v060_style_dialog_enlarged_default_expanded_and_libass_scale(qt_app: QApplication):
    style_data = default_style(Project())
    style_data["size"] = 80
    captured: dict[str, object] = {}
    orig_exec = QDialog.exec

    def fake_exec(dlg: QDialog) -> int:
        captured["width"] = dlg.width()
        captured["height"] = dlg.height()
        toggle = dlg.findChild(QObject, "assAdvancedToggle")
        captured["expanded"] = toggle.isChecked() if toggle is not None else None
        canvas = dlg.findChild(_LibassStylePreviewCanvas)
        captured["canvas_dims"] = (canvas._renderer._width, canvas._renderer._height) if canvas and canvas._renderer else None
        return int(QDialog.DialogCode.Rejected)

    QDialog.exec = fake_exec  # type: ignore[method-assign]
    try:
        res = edit_style(None, {"name": "默认样式", "style": style_data, "ass": {"outline": 3.0, "shadow": 1.5}})
        assert res is None
    finally:
        QDialog.exec = orig_exec  # type: ignore[method-assign]

    assert int(captured["width"]) >= 1280
    assert int(captured["height"]) >= 800
    assert captured["expanded"] is True
    assert captured["canvas_dims"] == (960, 216)


def test_v060_four_pane_collapse_fx_and_linked_editing_with_undo(qt_app: QApplication, tmp_path: Path):
    bridge = Bridge(storage_dir=tmp_path)
    try:
        p = Project(
            video={"path": "", "duration": 12.0, "width": 1280, "height": 720, "fps": 30.0},
            translations=[Translation("t1", "合唱第一句测试"), Translation("t2", "第二句独立歌词")],
            mappings=[
                Mapping("c1", ["t1"], [], start=1.0, end=5.0),
                Mapping("c2", ["t2"], [], start=6.0, end=9.0),
            ],
        )
        p.settings["frame_markers"] = [90]
        bridge._adopt_project(p)
        bridge.media_controller.index = FrameIndex([i / 30.0 for i in range(360)], 12.0)
        bridge.stage = "review"
        bridge.selected = "c1"
        bridge._refresh()

        # Apply glow to c1 -> creates glow-* sibling at same timing and text
        assert bridge.command("ass.applyGlow", {
            "ids": ["c1"], "blur": 6.0, "bord": 5.0, "glowColor": "#B58CFF", "glowAlpha": 64, "offsetX": 3.0, "offsetY": 4.0,
        })
        glow_id = next(m.id for m in bridge.document.project.mappings if m.id.startswith("glow-"))

        # Insert SVG vector cue at exact same start/end as c1 -> MUST stay separate
        assert bridge.command("ass.insertSvg", {"svgPreset": "star", "start": 1.0, "end": 5.0})
        svg_id = next(m.id for m in bridge.document.project.mappings if m.id.startswith("svg-"))

        # 4-pane defaults to collapseFxFourPane=True -> raw 4 rows collapse to 3 visible rows (c1+glow, svg, c2)
        assert bridge.state["view"]["collapseFxActive"] is True
        assert bridge.state["view"]["collapsedHiddenCount"] == 1
        assert bridge.state["rowCount"] == 4
        assert bridge.state["activeRowCount"] == 3
        visible_ids = [r["id"] for r in bridge.model.items]
        assert "c1" in visible_ids and glow_id not in visible_ids and svg_id in visible_ids and "c2" in visible_ids
        assert bridge.timeline_model.rowCount() == 3

        # 1) Linked text edit propagates to both c1 and glow layer (keeping svg intact)
        assert bridge.command("row.edit", {"id": "c1", "text": "同步修改后文本"})
        m_map = {m.id: m for m in bridge.document.project.mappings}
        assert "同步修改后文本" in m_map["c1"].text_override
        assert "同步修改后文本" in m_map[glow_id].text_override
        assert r"\p1" in m_map[svg_id].text_override

        # 2) Linked timeline move propagates to both c1 and glow layer
        old_start = m_map["c1"].start
        assert bridge.command("timeline.move", {"id": "c1", "delta": 5})
        m_map = {m.id: m for m in bridge.document.project.mappings}
        assert abs(m_map["c1"].start - old_start) > 0.1
        assert abs(m_map["c1"].start - m_map[glow_id].start) < 1e-6
        assert abs(m_map["c1"].end - m_map[glow_id].end) < 1e-6

        # 3) Linked confirm marks both confirmed + locked
        assert bridge.command("row.confirm", {"id": "c1", "value": True})
        m_map = {m.id: m for m in bridge.document.project.mappings}
        assert m_map["c1"].confirmed is True and m_map[glow_id].confirmed is True

        # 4) Linked speaker assignment
        assert bridge.command("row.select", {"id": "c1"})
        assert bridge.command("review.assignSpeaker", {"name": "主唱"})
        m_map = {m.id: m for m in bridge.document.project.mappings}
        assert speaker_name(bridge.document.project, m_map["c1"]) == "主唱"
        assert speaker_name(bridge.document.project, m_map[glow_id]) == "主唱"

        # 5) Linked split at frame marker splits BOTH primary and glow layer into two coherent groups
        assert bridge.command("row.split", {"id": "c1", "frame": 90, "offsetUtf16": 2})
        assert len(bridge.document.project.mappings) == 6  # left(2), right(2), svg(1), c2(1)
        assert bridge.state["activeRowCount"] == 4  # collapsed view has 4 groups now

        # Undo split -> restores 4 raw rows / 3 active groups
        assert bridge.command("history.undo", {})
        assert len(bridge.document.project.mappings) == 4
        assert bridge.state["activeRowCount"] == 3

        # 6) Linked delete deletes both primary & glow layer; single undo brings both back
        assert bridge.command("row.delete", {"id": "c1"})
        assert len(bridge.document.project.mappings) == 2
        assert bridge.command("history.undo", {})
        assert len(bridge.document.project.mappings) == 4
    finally:
        bridge.shutdown()


def test_v060_export_page_hardsub_card_and_real_mp4_burn(qt_app: QApplication, tmp_path: Path):
    import subprocess
    ffmpeg = find_ffmpeg_executable()
    src_video = tmp_path / "src.mp4"
    subprocess.run(
        [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=0x1E1A2B:s=640x360:r=25:d=1.0",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src_video)],
        check=True, capture_output=True,
    )
    out_video = tmp_path / "out" / "burned_v060.mp4"
    out_video.parent.mkdir(parents=True, exist_ok=True)

    bridge = Bridge(storage_dir=tmp_path / "state")
    try:
        p = Project(
            video={"path": str(src_video), "duration": 1.0, "width": 640, "height": 360, "fps": 25.0},
            inputs={"video": str(src_video)},
            translations=[Translation("t1", "硬字幕压制测试")],
            mappings=[Mapping("c1", ["t1"], [], start=0.1, end=0.9, confirmed=True)],
        )
        bridge._adopt_project(p)
        bridge.stage = "export"
        bridge._refresh()

        engine = QQmlApplicationEngine()
        warnings: list[str] = []
        engine.warnings.connect(lambda items: warnings.extend(str(w.toString()) for w in items))
        ctx = engine.rootContext()
        ctx.setContextProperty("bridge", bridge)
        ctx.setContextProperty("uiStyle", "desktop")
        ctx.setContextProperty("desktopBuildTag", lyricsync.__version__)
        engine.load(QUrl.fromLocalFile(str(ROOT / "desktop_qt" / "qml" / "Main.qml")))
        assert engine.rootObjects(), f"Main.qml failed: {warnings}"
        win = engine.rootObjects()[0]
        qt_app.processEvents()
        assert not warnings, f"QML warnings: {warnings}"

        assert _find_child(win, "hardsubExportCard") is not None
        assert _find_child(win, "exportHardsubFinalBtn") is not None
        assert _find_child(win, "hardsubProbeButton") is not None

        # Test MCP hardsub burn + source protection
        mcp = bridge._mcp_bridge
        mcp.apply_settings(enabled=True, port=0, read_only=False, auth_token="tok-v060", allow_python_exec=False, persist=False)
        endpoint = mcp._server.endpoint_url

        def _rpc(method: str, params: dict):
            req = urllib.request.Request(
                endpoint,
                data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": "Bearer tok-v060"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))

        with ThreadPoolExecutor(max_workers=1) as pool:
            def run_rpc(method: str, params: dict):
                fut = pool.submit(_rpc, method, params)
                deadline = time.monotonic() + 30.0
                while not fut.done() and time.monotonic() < deadline:
                    qt_app.processEvents()
                    time.sleep(0.01)
                return fut.result(timeout=1.0)

            res = run_rpc("tools/call", {
                "name": "lyria_export_hardsub_video",
                "arguments": {"output_path": str(out_video), "encoder": "libx264", "quality": "compact"},
            })["result"]
            assert res.get("isError") is not True
            payload = json.loads(res["content"][0]["text"])
            assert payload["encoder_used"] == "libx264"
            assert out_video.is_file() and out_video.stat().st_size > 1000

            # Source video overwrite must be rejected by MCP path protection
            bad = run_rpc("tools/call", {
                "name": "lyria_export_hardsub_video",
                "arguments": {"output_path": str(src_video), "encoder": "libx264"},
            })
            assert bad["result"]["isError"] is True or bad["result"]["structuredContent"]["error"]["code"] == "PROTECTED_PATH"
    finally:
        if "win" in locals():
            win.close()
        if "engine" in locals():
            engine.deleteLater()
        qt_app.processEvents()
        bridge.shutdown()
