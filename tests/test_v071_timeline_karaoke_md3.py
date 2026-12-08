# -*- coding: utf-8 -*-
"""Regression tests for Lyria v0.7.1: scrubbing, drag scope clarity, simultaneous 1-3 lines, main-timeline karaoke editing, fixed header height, and MD3 motion components."""
from __future__ import annotations

import os
from pathlib import Path
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import QMetaObject, QPointF, QUrl, Qt
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import pytest

from desktop_qt.controller import Bridge
from desktop_qt.media import Request
from lyricsync.export import render_project_ass
from lyricsync.karaoke import build_even_karaoke_units
from lyricsync.model import Lyric, Mapping, Translation
from tools.qt_event_loop_wait import delay

ROOT = Path(__file__).resolve().parents[1]
QML_ROOT = ROOT / "desktop_qt" / "qml"


def _walk_items(item):
    if item is None:
        return
    yield item
    if hasattr(item, "childItems"):
        for child in item.childItems():
            yield from _walk_items(child)


def _find(root, name: str):
    if root is None:
        return None
    start = root.contentItem() if hasattr(root, "contentItem") else root
    for item in _walk_items(start):
        try:
            if item.objectName() == name:
                return item
        except Exception:
            pass
    if hasattr(root, "findChild"):
        found = root.findChild(QObject_type(), name)
        if found is not None:
            return found
    return None


def QObject_type():
    from PySide6.QtCore import QObject
    return QObject


def _click_item(win, item: QQuickItem):
    pos = item.mapToScene(QPointF(item.width() / 2.0, item.height() / 2.0)).toPoint()
    QTest.mouseClick(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
    delay(30)


@pytest.fixture
def qt_app():
    if QApplication.instance() is None:
        QQuickStyle.setStyle("Basic")
    return QApplication.instance() or QApplication([])


def test_decode_request_scrubbing_flag_and_preserve_measured_karaoke(qt_app, tmp_path):
    req = Request(epoch=1, transport=2, sequence=5, frame=120, requested_at=1.0, scrubbing=True)
    assert req.scrubbing is True

    bridge = Bridge(storage_dir=tmp_path / "storage")
    try:
        p = bridge.document.project
        p.video = dict(width=1920, height=1080, duration=12.0)
        p.lyrics = [Lyric("l0", "輝く夜空", 0.5, 2.5), Lyric("l1", "星が降る", 3.0, 5.0)]
        p.translations = [Translation("t0", "闪耀的夜空"), Translation("t1", "繁星降落")]
        measured_units = build_even_karaoke_units("輝く夜空", 0.5, 2.5, language="ja")
        for u in measured_units:
            u["origin"] = "nextfire"
        measured_units[0]["end"] = 1.1
        measured_units[1]["start"] = 1.1
        p.mappings = [
            Mapping("m0", ["t0"], lyric_ids=["l0"], start=0.5, end=2.5, karaoke_units=measured_units),
            Mapping("m1", ["t1"], lyric_ids=["l1"], start=3.0, end=5.0),
        ]
        p.settings.update(language="ja")
        bridge.selected = "m1"
        bridge._changed()

        # Generating karaoke across all cues must preserve measured units on m0 and populate m1
        assert bridge.command("karaoke.generate", {"scope": "all"}) is True
        assert abs(bridge._row("m0").karaoke_units[0]["end"] - 1.1) < 1e-6
        assert len(bridge._row("m1").karaoke_units) >= 1

        # Test tapNextBoundary moves a boundary on m1 cleanly
        m1_units = bridge._row("m1").karaoke_units
        if len(m1_units) >= 2:
            target_t = round((m1_units[0]["start"] + m1_units[1]["end"]) * 0.5, 3)
            assert bridge.command("karaoke.tapNextBoundary", {"cueId": "m1", "timeSeconds": target_t}) is True
            assert abs(bridge._row("m1").karaoke_units[0]["end"] - target_t) <= 0.005
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)


def test_simultaneous_1_to_3_lines_lossless_switch_and_lead_in(qt_app, tmp_path):
    bridge = Bridge(storage_dir=tmp_path / "sim")
    try:
        p = bridge.document.project
        p.video = dict(width=1920, height=1080, duration=20.0)
        p.translations = [
            Translation("t0", "第一句歌词"),
            Translation("t1", "第二句歌词"),
            Translation("t2", "第三句歌词"),
        ]
        p.mappings = [
            Mapping("m0", ["t0"], start=2.0, end=4.0),
            Mapping("m1", ["t1"], start=4.5, end=6.5),
            Mapping("m2", ["t2"], start=7.0, end=9.0),
        ]
        for idx, m in enumerate(p.mappings):
            m.karaoke_units = build_even_karaoke_units(p.translations[idx].text, m.start, m.end, language="ja")
        bridge._changed()

        # Switch to 2 simultaneous lines (KTV staggered dual row) with 1.5s lead-in
        assert bridge.command("settings.set", {"key": "simultaneousLines", "value": 2}) is True
        assert bridge.command("settings.set", {"key": "karaokeLeadInSeconds", "value": 1.5}) is True
        assert bridge.command("karaoke.setExportMode", {"mode": "inline_kf"}) is True

        ass_2 = render_project_ass(p)
        # m1 starts singing at 4.5s; with 1.5s lead-in it appears at 3.0s with silent \k150 prefix
        assert "0:00:03.00,0:00:06.50" in ass_2
        assert r"{\k150}" in ass_2
        # Original cue timestamps in model remain completely untouched (lossless)
        assert (p.mappings[1].start, p.mappings[1].end) == (4.5, 6.5)

        # Switch to 3 lines
        assert bridge.command("settings.set", {"key": "simultaneousLines", "value": 3}) is True
        ass_3 = render_project_ass(p)
        assert "0:00:05.50,0:00:09.00" in ass_3

        # Switch back to 1 line seamlessly restores original start time
        assert bridge.command("settings.set", {"key": "simultaneousLines", "value": 1}) is True
        ass_1 = render_project_ass(p)
        assert "0:00:04.50,0:00:06.50" in ass_1
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)


def test_v071_qml_header_fixed_toggle_md3_controls_and_timeline_karaoke(qt_app, tmp_path):
    engine = QQmlApplicationEngine()
    warnings = []
    engine.warnings.connect(lambda items: warnings.extend(str(w.toString()) for w in items))
    bridge = Bridge(storage_dir=tmp_path / "qml_v071")
    try:
        p = bridge.document.project
        p.video = dict(width=1920, height=1080, duration=15.0)
        p.lyrics = [Lyric("l0", "星を巡る", 0.5, 4.0)]
        p.translations = [Translation("t0", "巡游星海")]
        p.mappings = [
            Mapping(
                "m0",
                ["t0"],
                lyric_ids=["l0"],
                start=0.5,
                end=4.0,
                karaoke_units=build_even_karaoke_units("星を巡る", 0.5, 4.0, language="ja"),
            )
        ]
        p.settings.update(language="ja", karaoke_export_mode="inline_kf", motion=False)
        bridge.media_controller.open_virtual(15.0)
        bridge._entry_mode = bridge.document.entry_mode = "audio"
        bridge.stage = "import"
        bridge._startup_visible = False
        bridge.selected = "m0"
        bridge._changed()

        engine.rootContext().setContextProperty("bridge", bridge)
        engine.load(QUrl.fromLocalFile(str(QML_ROOT / "Main.qml")))
        assert engine.rootObjects(), "Main.qml failed to load"
        win = engine.rootObjects()[0]
        delay(80)

        # 1. Fixed top header height across import -> review -> export (no vertical jump)
        header = _find(win, "projectHeader")
        stage_bar = _find(win, "workflowStageBar")
        assert header is not None and stage_bar is not None
        h_import = float(header.height())
        sb_import = float(stage_bar.height())

        # Check auto-timing style card in ImportPanel for karaoke & 1-3 lines
        style_card = _find(win, "autoTimingStyleCard")
        assert style_card is not None and style_card.isVisible()
        sim_pill = _find(win, "autoTimingSimultaneousPill")
        assert sim_pill is not None

        bridge.navigate("review") if hasattr(bridge, "navigate") else None
        bridge.command("stage.set", {"stage": "review"})
        delay(60)
        h_review = float(header.height())
        sb_review = float(stage_bar.height())
        assert abs(h_import - h_review) < 0.5
        assert abs(sb_import - sb_review) < 0.5

        # 2. Single fixed-position button toggles fullWidthReview & changes label in-place
        toggle_btn = _find(win, "reviewToggleFullWidthBtn")
        assert toggle_btn is not None and toggle_btn.isVisible()
        assert toggle_btn.property("text") == "全宽特效"
        pos_before = toggle_btn.mapToScene(QPointF(0, 0))

        _click_item(win, toggle_btn)
        delay(60)
        assert win.property("fullWidthReview") is True
        assert toggle_btn.property("text") == "返回四窗"
        pos_after = toggle_btn.mapToScene(QPointF(0, 0))
        assert abs(pos_before.x() - pos_after.x()) < 1.0
        assert abs(pos_before.y() - pos_after.y()) < 1.0

        # Also check full stage drag scope pill exists
        full_scope_pill = _find(win, "fullStageDragScopePill")
        assert full_scope_pill is not None and full_scope_pill.property("currentId") == "global"

        _click_item(win, toggle_btn)
        delay(60)
        assert win.property("fullWidthReview") is False
        assert toggle_btn.property("text") == "全宽特效"

        # 3. Preview drag scope pill & quick reset button visibility
        prev_scope_pill = _find(win, "previewDragScopePill")
        assert prev_scope_pill is not None and prev_scope_pill.property("currentId") == "global"
        assert float(prev_scope_pill.property("radius")) == 7.0
        prev_slider = _find(win, "previewDragScopePill_slider")
        assert prev_slider is not None and float(prev_slider.property("radius")) == 5.0
        reset_pos_btn = _find(win, "quickResetCuePosBtn")
        assert reset_pos_btn is not None and not reset_pos_btn.isVisible()
        assert bridge.command("subtitle.moveCue", {"cueId": "m0", "x": 500.0, "y": 400.0})
        delay(40)
        assert reset_pos_btn.isVisible() is True
        _click_item(win, reset_pos_btn)
        delay(40)
        assert reset_pos_btn.isVisible() is False

        # 4. Main timeline karaoke mode switch reveals syllable overlay & boundary handles
        k_pill = _find(win, "timelineKaraokeModePill")
        assert k_pill is not None and float(k_pill.property("radius")) == 7.0
        k_slider = _find(win, "timelineKaraokeModePill_slider")
        assert k_slider is not None and float(k_slider.property("radius")) == 5.0
        k_seg = _find(win, "timelineKaraokeModePill_karaoke")
        assert k_seg is not None
        _click_item(win, k_seg)
        delay(60)
        k_overlay = _find(win, "timelineKaraokeOverlay_m0")
        assert k_overlay is not None and k_overlay.isVisible() is True

        # 5. Export stage keeps identical header height
        bridge.command("stage.set", {"stage": "export"})
        delay(60)
        assert abs(float(header.height()) - h_import) < 0.5

        critical_warnings = [w for w in warnings if "TypeError" in w or "ReferenceError" in w or "Cannot assign" in w]
        assert not critical_warnings, critical_warnings
    finally:
        for obj in engine.rootObjects():
            obj.close()
        engine.clearComponentCache()
        del engine
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)


def test_v071_toggle_bloom_no_white_flash_preview_header_shortcuts_and_dialog_pop(qt_app, tmp_path):
    from PySide6.QtWidgets import QDialog
    from desktop_qt.native_theme import AppDialogTheme

    engine = QQmlApplicationEngine()
    warnings = []
    engine.warnings.connect(lambda items: warnings.extend(str(w.toString()) for w in items))
    bridge = Bridge(storage_dir=tmp_path / "qml_v071_polish")
    try:
        assert bridge.command("media.open", {"path": str(ROOT / "examples/synthetic_mv.mp4")})
        for _ in range(100):
            if bridge.media.get("ready"):
                break
            delay(40)
        bridge.document.project.translations = [Translation("t1", "测试歌词")]
        bridge.document.project.mappings = [Mapping("m1", ["t1"], start=0.2, end=1.2)]
        bridge.selected = "m1"
        bridge.stage = "import"
        bridge._startup_visible = False
        bridge._changed()

        engine.rootContext().setContextProperty("bridge", bridge)
        engine.load(QUrl.fromLocalFile(str(QML_ROOT / "Main.qml")))
        assert engine.rootObjects()
        win = engine.rootObjects()[0]
        win.show()
        delay(220)

        # 1. Stage switch import -> review keeps makeWorkspaceMotion opacity == 1.0 (no white flash)
        make_motion = _find(win, "makeWorkspaceMotion")
        assert make_motion is not None
        assert bridge.command("stage.set", {"stage": "review"})
        assert float(make_motion.opacity()) >= 0.99
        delay(220)

        # 2. Toggling subtitlePreview does NOT resize previewHeader or videoViewport
        prev_hdr = _find(win, "previewHeader")
        vid_vp = _find(win, "videoViewport")
        assert prev_hdr is not None and vid_vp is not None
        hdr_h_before = float(prev_hdr.height())
        vp_h_before = float(vid_vp.height())
        assert bridge.command("settings.set", {"key": "subtitlePreview", "value": False})
        delay(180)
        assert abs(float(prev_hdr.height()) - hdr_h_before) < 0.1
        assert abs(float(vid_vp.height()) - vp_h_before) < 0.1
        assert bridge.command("settings.set", {"key": "subtitlePreview", "value": True})
        delay(180)

        # 3. Clean Option 3 bloom pill (no bottom underline) + PR-style exclusive 3-tool invariant
        assert _find(win, "followCurrentButton_toggleBar") is None
        follow_bloom = _find(win, "followCurrentButton_bloomPill")
        fx_btn = _find(win, "toggleFourPaneAssBarBtn")
        fx_bloom = _find(win, "toggleFourPaneAssBarBtn_bloomPill")
        assert follow_bloom is not None and float(follow_bloom.opacity()) > 0.95
        assert fx_btn is not None and fx_bloom is not None and float(fx_bloom.opacity()) < 0.05
        _click_item(win, fx_btn)
        delay(240)
        assert float(fx_bloom.opacity()) > 0.95

        tools = [_find(win, n) for n in ("timelineSelectTool", "timelineRazorTool", "timelineHandTool")]
        assert all(t is not None for t in tools)
        for tool_btn in tools:
            _click_item(win, tool_btn)
            assert sum(bool(b.property("checked")) for b in tools) == 1
            # Re-clicking the already active tool must NEVER uncheck it
            _click_item(win, tool_btn)
            assert bool(tool_btn.property("checked")) is True
            assert sum(bool(b.property("checked")) for b in tools) == 1
        _click_item(win, tools[0])

        toggle_btn = _find(win, "reviewToggleFullWidthBtn")
        bloom = _find(win, "reviewToggleFullWidthBtn_bloomPill")
        assert toggle_btn is not None and bloom is not None
        _click_item(win, toggle_btn)
        delay(30)
        assert toggle_btn.property("text") == "返回四窗"
        delay(230)
        assert float(bloom.opacity()) > 0.95 and abs(float(bloom.scale()) - 1.0) < 0.05
        _click_item(win, toggle_btn)
        delay(220)

        # 4. CommandPalette (Ctrl+P) search & Shortcuts dialog completeness
        cmd_pal = _find(win, "commandPalette")
        assert cmd_pal is not None
        QMetaObject.invokeMethod(cmd_pal, "openPalette")
        delay(60)
        assert bool(cmd_pal.property("visible")) is True
        delay(200)
        assert bool(cmd_pal.property("opened")) is True
        cmd_pal.setProperty("query", "分离")
        delay(30)
        filtered = cmd_pal.property("filteredItems")
        filtered_list = filtered.toVariant() if hasattr(filtered, "toVariant") else list(filtered)
        assert len(filtered_list) >= 1 and any(it["key"] == "vocalSep" for it in filtered_list)
        QMetaObject.invokeMethod(cmd_pal, "close")
        delay(40)

        # 5. Export sets lastExportedPath & surfaces toastRevealExportBtn
        srt_out = tmp_path / "out_check.srt"
        assert bridge.command("export.ass", {"path": str(srt_out), "format": "srt", "draft": True, "overwrite": True})
        for _ in range(50):
            if srt_out.is_file() and (bridge.state.get("export") or {}).get("lastExportedPath"):
                break
            delay(30)
        assert Path(bridge.state["export"]["lastExportedPath"]) == srt_out.resolve()
        delay(40)
        reveal_btn = _find(win, "toastRevealExportBtn")
        assert reveal_btn is not None and reveal_btn.isVisible()
        win.setProperty("noticeText", "")
        delay(40)

        sc_lbl = _find(win, "shortcutsContentLabel")
        assert sc_lbl is not None
        sc_txt = str(sc_lbl.property("text") or "")
        for key_doc in ("Ctrl + P", "F4", "B：", "Ctrl + K", "Delete", "Ctrl + O", "Shift + F6", "Alt + 拖动预览字幕"):
            assert key_doc in sc_txt, f"Missing shortcut {key_doc!r}"

        # 5. Native QDialog pop-up animation via AppDialogTheme
        theme_filter = AppDialogTheme(qt_app)
        qt_app.installEventFilter(theme_filter)
        dlg = QDialog()
        try:
            dlg.setProperty("lyriaForceDialogMotion", True)
            dlg.resize(320, 200)
            dlg.move(200, 200)
            dlg.show()
            assert 0.0 < dlg.windowOpacity() < 1.0
            delay(230)
            assert abs(dlg.windowOpacity() - 1.0) < 0.02
            assert dlg.pos().y() == 200
        finally:
            dlg.close()
            qt_app.removeEventFilter(theme_filter)

        assert not warnings, warnings
    finally:
        for obj in engine.rootObjects():
            obj.close()
        engine.clearComponentCache()
        del engine
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)


def test_v071_empty_fx_auto_sample_cue_export_primary_and_changelog_plain(qt_app, tmp_path):
    engine = QQmlApplicationEngine()
    warnings = []
    engine.warnings.connect(lambda items: warnings.extend(str(w.toString()) for w in items))
    bridge = Bridge(storage_dir=tmp_path / "qml_v071_empty")
    try:
        bridge._entry_mode = bridge.document.entry_mode = "edit"
        bridge.stage = "review"
        bridge._startup_visible = False
        bridge._changed()

        engine.rootContext().setContextProperty("bridge", bridge)
        engine.load(QUrl.fromLocalFile(str(QML_ROOT / "Main.qml")))
        assert engine.rootObjects(), "Main.qml failed to load"
        win = engine.rootObjects()[0]
        win.show()
        delay(80)

        # 1. Export button uses distinct primary styling & changelog avoids dev jargon
        export_btn = _find(win, "exportStageButton")
        assert export_btn is not None and export_btn.property("primary") is True

        changelog_lbl = _find(win, "changelogTextLabel")
        assert changelog_lbl is not None
        log_txt = str(changelog_lbl.property("text") or "")
        for section in ("Lyria v0.7.1 测试版", "【新增功能】", "【体验优化】", "【问题修复】", "Lyria v0.6.4 测试版"):
            assert section in log_txt, f"Missing formal section {section!r} in changelog"
        assert "v0.7.0" not in log_txt
        for jargon in ("MD3", "GOP", "水波纹", "libass", "mipmap", "noWinIME", "多 PASS"):
            assert jargon not in log_txt, f"Unexpected jargon {jargon!r} in changelog"

        # 2. Empty project entering FullWidthReview can click FX buttons immediately
        win.setProperty("fullWidthReview", True)
        delay(220)
        sample_btn = _find(win, "fullEmptyCreateSampleBtn")
        assert sample_btn is not None and sample_btn.isVisible() and sample_btn.isEnabled()

        apply_glow = _find(win, "fullGlowApplySelectedBtn")
        assert apply_glow is not None and apply_glow.isEnabled()
        _click_item(win, apply_glow)
        delay(60)
        assert len(bridge.document.project.mappings) >= 1
        assert bool(bridge.selected)

        # 3. Karaoke tag button works directly from 'off' mode without deadlock
        k_tab = _find(win, "fullFxTab_karaoke")
        assert k_tab is not None
        _click_item(win, k_tab)
        delay(40)
        tag_k = _find(win, "karaokeTagBtn_k")
        assert tag_k is not None and tag_k.isEnabled()
        _click_item(win, tag_k)
        delay(40)
        assert bridge.state["settings"]["karaokeExportMode"] == "inline_kf"
        assert bridge.state["settings"]["karaokeTag"] == "k"

        critical_warnings = [w for w in warnings if "TypeError" in w or "ReferenceError" in w or "Cannot assign" in w]
        assert not critical_warnings, critical_warnings
    finally:
        for obj in engine.rootObjects():
            obj.close()
        engine.clearComponentCache()
        del engine
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)
