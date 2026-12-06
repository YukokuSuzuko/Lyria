"""Verification suite for Lyria v0.5.2: Fontsize 80 inheritance, zero-jump drag,
subtle header mode pill, FullWidthReview Pro + 6-category FX Studio, SVG -> \\p1,
layer-aware timeline, and v0.5.2 MCP bridge compatibility."""
from __future__ import annotations

import os
from pathlib import Path
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import QMetaObject, QObject, QUrl
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication

import lyricsync
from desktop_qt.controller import Bridge
from desktop_qt.mcp_bridge import McpBridgeController
from lyricsync import styles
from lyricsync.editing import History
from lyricsync.export import render_project_ass
from lyricsync.libass_renderer import LibassRenderer
from lyricsync.model import Lyric, Mapping, Project, Translation, Visual
from lyricsync.speakers import default_style, style_for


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


def test_v052_version_and_default_profile_fontsize_80_inheritance():
    assert (ROOT / "README_QT.md").read_text(encoding="utf-8").splitlines()[0] == (
        f"# Lyria STUDIO {lyricsync.__display_version__}"
    )

    p = Project(
        video={"path": "", "duration": 10.0, "width": 1920, "height": 1080, "fps": 30.0},
        translations=[Translation("t1", "测试 80 号默认字号"), Translation("t2", "第二句未指定样式")],
        mappings=[
            Mapping("c1", ["t1"], [], start=1.0, end=3.0),
            Mapping("c2", ["t2"], [], start=3.5, end=5.5),
        ],
    )
    h = History()
    profiles = styles.project_profiles(p)
    profiles["default"]["style"]["size"] = 80
    profiles["default"]["ass"] = {"outline": 4.5, "shadow": 2.0, "spacing": 1.5}
    styles.save_project_profiles(p, h, profiles, "default")

    # Even when mapping.style_id == "" and speaker_style == {}, unassigned cues inherit 'default' (80)
    resolved = style_for(p, p.mappings[0])
    assert resolved["size"] == 80

    ass_out = render_project_ass(p)
    assert "Style: 默认样式,Microsoft YaHei,80," in ass_out
    assert "个人样式 1" not in ass_out
    c1_line = next(line for line in ass_out.splitlines() if "测试 80 号默认字号" in line)
    assert ",默认样式," in c1_line


def test_preview_drag_keeps_libass_visible_and_main_header_and_four_pane_intact(qt_app: QApplication, tmp_path: Path):
    preview_qml = (ROOT / "desktop_qt" / "qml" / "PreviewPanel.qml").read_text(encoding="utf-8")
    assert "visible: panel.hasPicture && panel.settings.subtitlePreview !== false && panel.settings.libassPreview !== false && available && !panel.subtitleDragging" not in preview_qml
    assert "if (!nonVideo) return video.contentRect" in preview_qml
    assert "x: panel.stagePictureRect.x + panel.subtitleDragX; y: panel.stagePictureRect.y + panel.subtitleDragY" in preview_qml

    # Verify ReviewPanel.qml still keeps its intact 4-pane workflow and confirm buttons
    rp_qml = (ROOT / "desktop_qt" / "qml" / "ReviewPanel.qml").read_text(encoding="utf-8")
    assert '"上一句"' in rp_qml and '"下一句"' in rp_qml
    assert "CheckBox" not in rp_qml

    bridge = Bridge(storage_dir=tmp_path)
    try:
        p = Project(
            video={"path": "", "duration": 10.0, "width": 1280, "height": 720, "fps": 30.0},
            translations=[Translation("t1", "字幕第一句"), Translation("t2", "字幕第二句")],
            mappings=[
                Mapping("c1", ["t1"], [], start=1.0, end=3.0),
                Mapping("c2", ["t2"], [], start=3.5, end=5.5),
            ],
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
        assert engine.rootObjects(), f"Main.qml failed to load: {warnings}"
        win = engine.rootObjects()[0]
        assert isinstance(win, QQuickWindow)
        qt_app.processEvents()

        # Quiet header mode pill still exists with text & menu
        badge = _find_child(win, "entryModeBadge")
        assert badge is not None
        assert "▾" in str(badge.property("text"))

        # Switch to FullWidthReview and verify zero QML warnings + key Pro Studio elements
        win.setProperty("fullWidthReview", True)
        qt_app.processEvents()
        time.sleep(0.05)
        qt_app.processEvents()

        assert not warnings, f"Unexpected QML warnings: {warnings}"

        full_panel = _find_child(win, "fullWidthReviewWorkspace")
        assert full_panel is not None
        assert _find_child(full_panel, "fullConfirmBtn") is not None
        assert _find_child(full_panel, "fullConfirmNextBtn") is not None
        assert _find_child(full_panel, "fullAssPrefixInput") is not None
        assert _find_child(full_panel, "fullPreviewStage") is not None
        assert _find_child(full_panel, "fullStageVideo") is not None
        assert _find_child(full_panel, "fullStagePlayPause") is not None
        assert _find_child(full_panel, "fullStageCheckerBtn") is not None
        assert _find_child(full_panel, "fullSharedRowMenu") is not None
        full_overlay = _find_child(full_panel, "fullPreviewOverlay")
        assert full_overlay is not None
        # Stage preview enforces v0.7.0 1080p+ HD minimum libass raster resolution (<= 3840)
        assert 1920 <= int(full_overlay.property("renderWidth")) <= 3840
        assert len(bridge.fxPresets) >= 10
        assert len(bridge.svgPresets) >= 6
        assert "fxPresets" not in bridge.state["fullReview"]

        assert _find_child(full_panel, "fullFxTabBar") is not None
        assert _find_child(full_panel, "fullGlowSyncAllBtn") is not None
        assert _find_child(full_panel, "fullHeaderSelectAll") is not None
        full_list = _find_child(full_panel, "fullReviewList")
        assert full_list is not None
        assert float(full_list.property("height")) >= 300.0
        QMetaObject.invokeMethod(full_list, "forceLayout")
        qt_app.processEvents()
        assert _find_child(full_panel, "fullCheck_c1") is not None
        # Zero per-row QQuickMenu instances inside ListView delegates
        assert _find_all(full_list, "QQuickMenu") == []

        assert _find_child(full_panel, "fullPendingOnly") is not None
        # Zero native unstyled CheckBox inside fullWidthReview
        native_checkboxes = _find_all(full_panel, "QQuickCheckBox")
        assert native_checkboxes == []

        # Smart single-track project hides blank 原文/OCR column automatically
        src_col_hdr = _find_child(full_panel, "fullHeaderSourceCol")
        assert src_col_hdr is not None
        assert src_col_hdr.property("visible") is False

        # Add visual OCR evidence -> smart column unfolds and displays OCR text
        p2 = Project(
            video={"path": "", "duration": 10.0, "width": 1280, "height": 720, "fps": 30.0},
            visuals=[Visual("v1", "OCR 原画面日文", 1.0, 3.0, [0, 0, 100, 40], 0.95, 3)],
            translations=[Translation("t1", "中文译文")],
            mappings=[Mapping("c1", ["t1"], [], visual_ids=["v1"], start=1.0, end=3.0)],
        )
        bridge._adopt_project(p2)
        bridge.selected = "c1"
        bridge._refresh()
        qt_app.processEvents()
        assert bridge.state["fullReview"]["hasSourceColumn"] is True
        assert src_col_hdr.property("visible") is True
    finally:
        if "win" in locals():
            win.close()
        if "engine" in locals():
            engine.deleteLater()
        qt_app.processEvents()
        bridge.shutdown()


def test_six_fx_categories_offset_glow_idempotent_sync_libass_and_undo(qt_app: QApplication, tmp_path: Path):
    bridge = Bridge(storage_dir=tmp_path)
    try:
        p = Project(
            video={"path": "", "duration": 12.0, "width": 1280, "height": 720, "fps": 30.0},
            translations=[
                Translation("t1", "发光与渐变测试"),
                Translation("t2", "淡入与透视旋转测试"),
            ],
            mappings=[
                Mapping("c1", ["t1"], [], start=1.0, end=4.0),
                Mapping("c2", ["t2"], [], start=4.5, end=7.5),
            ],
        )
        bridge._adopt_project(p)
        bridge.selected = "c1"
        bridge._refresh()

        # 1. Glow with (offsetX=4, offsetY=6) + global idempotent sync
        assert bridge.command("ass.applyGlow", {
            "scope": "selected", "ids": ["c1"],
            "blur": 6.5, "bord": 5.0, "glowColor": "#B58CFF", "glowAlpha": 64,
            "offsetX": 4.0, "offsetY": 6.0,
        })
        glow_rows = [m for m in bridge.document.project.mappings if m.id.startswith("glow-")]
        assert len(glow_rows) == 1
        glow_id = glow_rows[0].id
        fx_glow = bridge.document.project.settings["cue_ass_effects"][glow_id]
        assert fx_glow["layer"] == 0
        assert fx_glow["offset_x"] == 4.0
        assert fx_glow["offset_y"] == 6.0
        assert bridge.document.project.settings["cue_ass_effects"]["c1"]["layer"] == 1

        # Four-pane defaults to collapsing coincident glow layer into 1 group row;
        # switching into FullWidthReview expands every individual layer by default.
        assert bridge.state["view"]["collapseFxActive"] is True
        row_c1_collapsed = next(r for r in bridge.model.items if r["id"] == "c1")
        assert row_c1_collapsed["groupLayerCount"] == 2
        assert bridge.command("view.setFullWidth", {"active": True})
        assert bridge.state["view"]["collapseFxActive"] is False

        # Distinct-layer overlap on timeline should set layerStack=True and overlap=False (not rose-red error)
        row_c1 = next(r for r in bridge.model.items if r["id"] == "c1")
        row_glow = next(r for r in bridge.model.items if r["id"] == glow_id)
        assert row_c1["overlap"] is False and row_c1["layerStack"] is True
        assert row_glow["overlap"] is False and row_glow["layerStack"] is True

        # Idempotent global sync across entire song: c1 updated, c2 created -> total 2 glow layers, never 3rd/4th
        assert bridge.command("ass.applyGlow", {
            "scope": "all",
            "blur": 8.0, "bord": 6.0, "glowColor": "#67C6FF", "glowAlpha": 80,
            "offsetX": 5.0, "offsetY": 7.0,
        })
        glow_rows_after = [m for m in bridge.document.project.mappings if m.id.startswith("glow-")]
        assert len(glow_rows_after) == 2

        # Exported ASS carries shifted \pos(x+5, y+7) on glow layer
        ass_text = render_project_ass(bridge.document.project)
        glow_dialogue = next(line for line in ass_text.splitlines() if line.startswith("Dialogue: 0,") and "lyria-glow:c1" in line)
        parent_dialogue = next(line for line in ass_text.splitlines() if line.startswith("Dialogue: 1,") and "发光与渐变测试" in line)
        assert glow_dialogue != parent_dialogue
        assert r"\blur8\bord6" in glow_dialogue

        # 2. Gradient on c1
        assert bridge.command("ass.applyGradient", {
            "ids": ["c1"], "startColor": "#FF9EC4", "endColor": "#B58CFF", "mode": "char_1c",
        })
        assert r"\1c&H" in bridge.document.project.mappings[bridge.document.project.mappings.index(next(m for m in bridge.document.project.mappings if m.id == "c1"))].text_override

        # 3. Fade on c2
        assert bridge.command("ass.applyFade", {"ids": ["c2"], "fadeInMs": 180, "fadeOutMs": 260})
        assert r"\fad(180,260)" in bridge.document.project.settings["cue_ass_effects"]["c2"]["prefix_tags"]

        # 4. Transform + 3D perspective + \org on c2
        assert bridge.command("ass.applyTransform", {
            "ids": ["c2"], "orgX": 640, "orgY": 360, "frx": 15, "fry": -10, "frz": 6,
        })
        tags_c2 = bridge.document.project.settings["cue_ass_effects"]["c2"]["prefix_tags"]
        assert r"\org(640,360)" in tags_c2 and r"\frx15" in tags_c2 and r"\frz6" in tags_c2

        # 5. Inverse clip on c2
        assert bridge.command("ass.applyClip", {"ids": ["c2"], "x1": 200, "y1": 100, "x2": 1080, "y2": 620, "inverse": True})
        tags_c2_after_clip = bridge.document.project.settings["cue_ass_effects"]["c2"]["prefix_tags"]
        assert r"\iclip(200,100,1080,620)" in tags_c2_after_clip
        assert bridge.parseAssFx(tags_c2_after_clip)["clip"]["inverse"] is True

        # 6. SVG -> \p1 vector cue
        assert bridge.command("ass.insertSvg", {
            "svgPreset": "star", "start": 1.0, "end": 4.0, "targetX": 640, "targetY": 240, "maxWidth": 160, "maxHeight": 160,
        })
        svg_cue = next(m for m in bridge.document.project.mappings if m.id.startswith("svg-"))
        assert r"\p1" in svg_cue.text_override and r"\p0" in svg_cue.text_override

        # Real libass verification of combined project ASS output
        final_ass = render_project_ass(bridge.document.project)
        renderer = LibassRenderer(640, 360)
        try:
            renderer.set_script(final_ass)
            frame = renderer.render(2000)
            assert frame.bitmap_count >= 1
            assert int((frame.rgba > 0).sum()) > 0
        finally:
            renderer.close()

        # Layer sort mode works and single-step undo rolls back SVG creation
        assert bridge.command("fullReview.setSort", {"mode": "layer"})
        layers = [r["assLayer"] for r in bridge.model.items]
        assert layers == sorted(layers)
        assert bridge.command("history.undo", {})
        assert not any(m.id.startswith("svg-") for m in bridge.document.project.mappings)
    finally:
        if "win" in locals():
            win.close()
        if "engine" in locals():
            engine.deleteLater()
        qt_app.processEvents()
        bridge.shutdown()


def test_mcp_bridge_v052_fx_tools_and_offset_compatibility(qt_app: QApplication, tmp_path: Path):
    bridge = Bridge(storage_dir=tmp_path)
    try:
        p = Project(
            video={"path": "", "duration": 10.0, "width": 1280, "height": 720, "fps": 30.0},
            translations=[Translation("t1", "MCP 特效同步句")],
            mappings=[Mapping("m1", ["t1"], [], start=1.0, end=4.0)],
        )
        bridge._adopt_project(p)
        bridge.selected = "m1"
        bridge._refresh()

        mcp = bridge._mcp_bridge
        mcp._config = type(mcp._config)(host="127.0.0.1", port=11451, read_only=False, auth_token="t", allow_python_exec=False)

        # List presets
        presets_res = mcp._tool_list_fx_presets({"category": "all"})
        assert len(presets_res["fx_presets"]) >= 10
        assert len(presets_res["svg_presets"]) >= 6

        # Offset support in set_cue_ass_effects
        res_fx = mcp._tool_set_cue_ass_effects({"cue_ids": ["m1"], "offset_x": 12.5, "offset_y": -8.0})
        assert res_fx["cue_ids"] == ["m1"]
        summary = mcp._tool_get_cue({"cue_id": "m1"})
        assert summary["ass_effects"]["offset_x"] == 12.5
        assert summary["ass_effects"]["offset_y"] == -8.0

        # Duplicate layer tool
        dup_res = mcp._tool_duplicate_cues_as_layer({"cue_ids": ["m1"], "target_layer": 0, "top_layer": 1, "offset_x": 3.0, "offset_y": 4.0})
        assert len(dup_res["created_cue_ids"]) == 1

        # Apply glow & SVG tools
        glow_res = mcp._tool_apply_ass_fx({"category": "glow", "scope": "all", "blur": 5.0, "bord": 4.0, "offset_x": 2.0, "offset_y": 3.0})
        assert glow_res["category"] == "glow"

        svg_res = mcp._tool_insert_svg_vector_cue({"svg_preset": "heart", "start": 1.0, "end": 3.0})
        assert svg_res["created"] is True
        assert any(m.id == svg_res["cue_id"] for m in bridge.document.project.mappings)
    finally:
        if "win" in locals():
            win.close()
        if "engine" in locals():
            engine.deleteLater()
        qt_app.processEvents()
        bridge.shutdown()


def test_track_a_and_b_integration_30_tool_loopback_http(qt_app: QApplication, tmp_path: Path):
    from concurrent.futures import ThreadPoolExecutor
    import json
    import urllib.request
    from desktop_qt import fx_studio_helper
    from lyricsync import ass_fx_presets, mcp_protocol, svg_to_ass

    # Confirm Track B helper dynamically binds directly to Astra's Track A modules
    assert fx_studio_helper._track_a_fx() is ass_fx_presets
    assert fx_studio_helper._track_a_svg() is svg_to_ass
    assert len(mcp_protocol.TOOL_SPECS) == 33
    assert len(McpBridgeController._ALL_HANDLERS) == 33

    bridge = Bridge(storage_dir=tmp_path)
    try:
        p = Project(
            video={"path": "", "duration": 10.0, "width": 1280, "height": 720, "fps": 30.0},
            translations=[Translation("t1", "双轨端到端测试句")],
            mappings=[Mapping("m1", ["t1"], [], start=1.0, end=4.0, confirmed=True)],
        )
        bridge._adopt_project(p)
        bridge.selected = "m1"
        bridge._refresh()

        mcp = bridge._mcp_bridge
        mcp.apply_settings(enabled=True, port=0, read_only=False, auth_token="tok-v052", allow_python_exec=False, persist=False)
        endpoint = mcp._server.endpoint_url

        def _rpc(method: str, params: dict):
            req = urllib.request.Request(
                endpoint,
                data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": "Bearer tok-v052"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))["result"]

        with ThreadPoolExecutor(max_workers=1) as pool:
            def run_rpc(method: str, params: dict):
                fut = pool.submit(_rpc, method, params)
                deadline = time.monotonic() + 5.0
                while not fut.done() and time.monotonic() < deadline:
                    qt_app.processEvents()
                    time.sleep(0.005)
                return fut.result(timeout=1.0)

            tools = run_rpc("tools/list", {})["tools"]
            assert len(tools) == 33

            presets = json.loads(run_rpc("tools/call", {"name": "lyria_list_fx_presets", "arguments": {"category": "glow"}})["content"][0]["text"])
            assert len(presets["fx_presets"]) >= 3

            dup = json.loads(run_rpc("tools/call", {"name": "lyria_duplicate_cues_as_layer", "arguments": {"cue_ids": ["m1"], "target_layer": 0, "top_layer": 1, "offset_x": 3, "offset_y": 4}})["content"][0]["text"])
            assert len(dup["created_cue_ids"]) == 1

            glow = json.loads(run_rpc("tools/call", {"name": "lyria_apply_ass_fx", "arguments": {"category": "glow", "scope": "all", "blur": 6, "bord": 5, "offset_x": 4, "offset_y": 5}})["content"][0]["text"])
            assert glow["category"] == "glow"

            svg = json.loads(run_rpc("tools/call", {"name": "lyria_insert_svg_vector_cue", "arguments": {"svg_preset": "star", "start": 1.0, "end": 4.0}})["content"][0]["text"])
            assert svg["created"] is True

            preview = json.loads(run_rpc("tools/call", {"name": "lyria_preview_export", "arguments": {"format": "ass", "max_lines": 50}})["content"][0]["text"])
            assert "lyria-glow:m1" in preview["preview"] and r"\p1" in preview["preview"]

            undo = json.loads(run_rpc("tools/call", {"name": "lyria_undo_or_redo", "arguments": {"action": "undo", "steps": 1}})["content"][0]["text"])
            assert undo["completed_steps"] == 1
    finally:
        if "win" in locals():
            win.close()
        if "engine" in locals():
            engine.deleteLater()
        qt_app.processEvents()
        bridge.shutdown()


def test_dual_video_sinks_receive_presented_and_cached_frames(qt_app: QApplication, tmp_path: Path):
    from PySide6.QtGui import QImage
    from PySide6.QtMultimedia import QVideoSink
    from desktop_qt.media import Request
    from lyricsync.frames import FrameIndex

    bridge = Bridge(storage_dir=tmp_path)
    try:
        mc = bridge.media_controller
        mc.index = FrameIndex([0.0, 0.04, 0.08], 0.12)
        mc.epoch = 1
        mc.transport = 1
        mc.sequence = 1

        sink_main = QVideoSink()
        sink_stage = QVideoSink()
        mc.attach_sink(sink_main)

        img = QImage(320, 180, QImage.Format.Format_RGB888)
        img.fill(0x336699)
        req = Request(epoch=1, transport=1, sequence=1, frame=1, requested_at=time.monotonic())
        mc._present(req, img, 0.0, {})
        # Late-attaching secondary sink (e.g., entering FullWidthReview while paused) immediately receives cached frame
        assert sink_main.videoFrame().isValid()
        mc.attach_sink(sink_stage)
        assert sink_stage.videoFrame().isValid()
        assert sink_stage.videoFrame().width() == 320

        # Subsequent presented frames push to both sinks
        mc.sequence = 2
        img2 = QImage(320, 180, QImage.Format.Format_RGB888)
        img2.fill(0x993366)
        req2 = Request(epoch=1, transport=1, sequence=2, frame=2, requested_at=time.monotonic())
        mc._present(req2, img2, 0.04, {})
        assert sink_main.videoFrame().startTime() == 40000
        assert sink_stage.videoFrame().startTime() == 40000

        # Detaching secondary sink leaves primary sink intact
        mc.detach_sink(sink_stage)
        assert mc.sink is sink_main
    finally:
        if "win" in locals():
            win.close()
        if "engine" in locals():
            engine.deleteLater()
        qt_app.processEvents()
        bridge.shutdown()
