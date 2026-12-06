"""Regression tests for Lyria v0.7.0 B2 (UI slimming) and B3 (Karaoke Studio + native noWinIME)."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

import numpy as np
from PySide6.QtCore import Q_ARG, QMetaObject, QPointF, QSizeF, Qt, QUrl
from PySide6.QtGui import QImage, QPainter
from PySide6.QtQml import QQmlApplicationEngine, QQmlProperty
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import pytest

from desktop_qt.ass_overlay import AssSubtitleOverlay
from desktop_qt.controller import Bridge
from desktop_qt.ime_guard import WindowsImeGuard
from lyricsync.export import render_project_ass
from lyricsync.model import Lyric, Mapping, Translation
from tools.qt_event_loop_wait import delay, wait_until

ROOT = Path(__file__).resolve().parents[1]
QML_ROOT = ROOT / "desktop_qt" / "qml"


def _walk(node, seen=None):
    if node is None:
        return
    if seen is None:
        seen = {}
    oid = id(node)
    if oid in seen:
        return
    seen[oid] = node
    yield node
    if hasattr(node, "contentItem"):
        try:
            ci = node.contentItem() if callable(node.contentItem) else node.contentItem
            yield from _walk(ci, seen)
        except Exception:
            pass
    if hasattr(node, "childItems"):
        for child in node.childItems():
            yield from _walk(child, seen)
    if hasattr(node, "children"):
        for child in node.children():
            yield from _walk(child, seen)


def _find(root, name):
    return next((it for it in _walk(root) if getattr(it, "objectName", lambda: "")() == name), None)


def _click_item(win, item):
    pt = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, pt)
    delay(45)


@pytest.fixture(scope="module")
def qt_app():
    QQuickStyle.setStyle("Basic")
    return QApplication.instance() or QApplication([])


def test_windows_ime_guard_mock_suspend_restore_and_cleanup():
    calls = []

    class FakeImm:
        def ImmAssociateContext(self, hwnd, ctx):
            handle = getattr(hwnd, "value", hwnd)
            val = getattr(ctx, "value", ctx)
            calls.append((int(handle), val))
            if val is None:
                return 0xBEEF + int(handle)
            return 0

    guard = WindowsImeGuard(imm_lib=FakeImm())
    assert guard.available is True
    assert guard.set_ime_suspended(0, True) is False

    # Suspend twice -> idempotent, only one imm call
    assert guard.set_ime_suspended(101, True) is True
    assert guard.is_suspended(101) is True
    assert guard.set_ime_suspended(101, True) is True
    assert calls == [(101, None)]

    # Restore -> re-associates saved HIMC
    assert guard.set_ime_suspended(101, False) is True
    assert guard.is_suspended(101) is False
    assert calls == [(101, None), (101, 0xBEEF + 101)]
    assert guard.set_ime_suspended(101, False) is False

    # restore_all cleans all active handles
    assert guard.set_ime_suspended(202, True) is True
    assert guard.set_ime_suspended(303, True) is True
    guard.restore_all()
    assert guard.is_suspended(202) is False
    assert guard.is_suspended(303) is False


def test_karaoke_commands_undo_redo_and_ass_libass_rendering(qt_app, tmp_path):
    bridge = Bridge(storage_dir=tmp_path / "karaoke_cmd")
    try:
        p = bridge.document.project
        p.video = dict(width=1280, height=720, duration=10.0)
        p.lyrics = [Lyric("l0", "星空の記憶", 0.2, 3.2), Lyric("l1", "夜明け前", 3.5, 5.5)]
        p.translations = [Translation("t0", "星空的记忆"), Translation("t1", "黎明之前")]
        p.mappings = [
            Mapping("m0", ["t0"], lyric_ids=["l0"], start=0.2, end=3.2, confirmed=True),
            Mapping("m1", ["t1"], lyric_ids=["l1"], start=3.5, end=5.5, confirmed=True),
        ]
        p.settings.update(language="ja", font="Noto Sans CJK SC", font_size=48, motion=False)
        bridge.selected = "m0"
        bridge.stage = "review"
        bridge._changed()

        # Generate selected cue karaoke units (tests fixed normalize_karaoke_units call & tokenizer)
        assert bridge.command("karaoke.generate", {"scope": "selected"}) is True
        m0 = bridge._row("m0")
        assert len(m0.karaoke_units) >= 2
        assert bridge.document.project.settings.get("karaoke_export_mode") == "inline_kf"

        # Generate all
        assert bridge.command("karaoke.generate", {"scope": "all"}) is True
        assert len(bridge._row("m1").karaoke_units) >= 2

        # Move boundary index=0 + undo + redo
        u0_before = bridge._row("m0").karaoke_units[0]["end"]
        u1_end = bridge._row("m0").karaoke_units[1]["end"]
        target_t = round((bridge._row("m0").karaoke_units[0]["start"] + u1_end) / 2 + 0.05, 3)
        assert bridge.command("karaoke.moveBoundary", {"cueId": "m0", "boundaryIndex": 0, "timeSeconds": target_t}) is True
        assert bridge._row("m0").karaoke_units[0]["end"] == pytest.approx(target_t, abs=1e-4)

        assert bridge.command("history.undo", {}) is True
        assert bridge._row("m0").karaoke_units[0]["end"] == pytest.approx(u0_before, abs=1e-4)
        assert bridge.command("history.redo", {}) is True
        assert bridge._row("m0").karaoke_units[0]["end"] == pytest.approx(target_t, abs=1e-4)

        # Update ruby
        assert bridge.command("karaoke.updateRuby", {"cueId": "m0", "unitIndex": 0, "ruby": "ほしぞら"}) is True
        assert bridge._row("m0").karaoke_units[0]["ruby"] == "ほしぞら"

        # Merge & split if enough text
        if len(bridge._row("m0").karaoke_units) >= 2 and len(bridge._row("m0").karaoke_units[0]["text"]) >= 1:
            count_before = len(bridge._row("m0").karaoke_units)
            assert bridge.command("karaoke.mergeUnits", {"cueId": "m0", "unitIndex": 0}) is True
            assert len(bridge._row("m0").karaoke_units) == count_before - 1
            if len(bridge._row("m0").karaoke_units[0]["text"]) >= 2:
                assert bridge.command("karaoke.splitUnit", {"cueId": "m0", "unitIndex": 0, "textOffset": 1}) is True
                assert len(bridge._row("m0").karaoke_units) == count_before

        # Render ASS across all 4 modes
        assert bridge.command("karaoke.setExportMode", {"mode": "inline_kf", "tag": "kf"}) is True
        ass_inline = render_project_ass(bridge.document.project)
        assert r"\kf" in ass_inline

        assert bridge.command("karaoke.setExportMode", {"mode": "aegisub_templater", "tag": "ko"}) is True
        ass_tmpl = render_project_ass(bridge.document.project)
        assert r"\ko" in ass_tmpl and "Comment:" in ass_tmpl and "karaoke" in ass_tmpl

        assert bridge.command("karaoke.setExportMode", {"mode": "furigana_dual", "tag": "k"}) is True
        measurer = bridge._build_karaoke_width_measurer(bridge.document.project)
        assert measurer is not None
        ass_dual = render_project_ass(bridge.document.project, measure_width=measurer)
        assert r"\pos(" in ass_dual and r"\k" in ass_dual
        # Also confirm 2-arg custom measure_width works without TypeError
        ass_dual_2arg = render_project_ass(bridge.document.project, measure_width=lambda t, s: len(t) * s * 0.5)
        assert r"\pos(" in ass_dual_2arg

        # Render furigana_dual through real libass overlay -> non-empty pixels
        overlay = AssSubtitleOverlay()
        overlay.renderWidth = 1280
        overlay.renderHeight = 720
        overlay.scriptText = ass_dual
        overlay.timestampMs = 500
        overlay.setSize(QSizeF(640, 360))
        img = QImage(640, 360, QImage.Format.Format_RGBA8888_Premultiplied)
        img.fill(0)
        p_paint = QPainter(img)
        try:
            overlay.paint(p_paint)
        finally:
            p_paint.end()
        arr = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(360, img.bytesPerLine())[:, : 640 * 4].reshape(360, 640, 4)
        assert int((arr[:, :, 3] > 20).sum()) > 50

        # Off mode omits karaoke tags
        assert bridge.command("karaoke.setExportMode", {"mode": "off"}) is True
        ass_off = render_project_ass(bridge.document.project)
        assert r"\kf" not in ass_off and r"\k0\fscx" not in ass_off

        # Clear cue karaoke units
        assert bridge.command("karaoke.clear", {"scope": "selected"}) is True
        assert bridge._row("m0").karaoke_units == []
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)


def test_b2_ui_slimming_timeline_centering_and_b3_qml_wiring(qt_app, tmp_path):
    engine = QQmlApplicationEngine()
    warnings = []
    engine.warnings.connect(lambda items: warnings.extend(str(w.toString()) for w in items))

    ime_calls = []
    bridge = Bridge(storage_dir=tmp_path / "qml_v070")
    orig_guard_set = bridge._ime_guard.set_ime_suspended

    def _tracked_guard(hwnd, suspended):
        ime_calls.append((int(hwnd), bool(suspended)))
        return orig_guard_set(hwnd, suspended)

    bridge._ime_guard.set_ime_suspended = _tracked_guard

    try:
        p = bridge.document.project
        p.video = dict(width=1920, height=1080, duration=10.0)
        p.lyrics = [Lyric(f"l{i}", "星空 記憶" if i == 5 else f"星{i}光", 0.2 + i * 0.8, 0.8 + i * 0.8) for i in range(10)]
        p.translations = [Translation(f"t{i}", f"歌词第 {i + 1} 行") for i in range(10)]
        p.mappings = [
            Mapping(f"m{i}", [f"t{i}"], lyric_ids=[f"l{i}"], start=0.2 + i * 0.8, end=0.8 + i * 0.8, confirmed=(i % 2 == 0))
            for i in range(10)
        ]
        p.settings.update(language="ja", motion=False, no_win_ime=True)
        bridge.stage = "review"
        bridge._startup_visible = False
        bridge.selected = "m0"
        bridge._changed()

        engine.rootContext().setContextProperty("bridge", bridge)
        engine.load(QUrl.fromLocalFile(str(QML_ROOT / "Main.qml")))
        assert engine.rootObjects(), "Main.qml failed to load"
        win = engine.rootObjects()[0]
        delay(80)

        # 1. B2/v0.7.1: MD3 mode pill in wide window + frameless entryModeBadge in narrow window & removed topReviewModeSwitch
        assert _find(win, "topReviewModeSwitch") is None
        mode_pill = _find(win, "headerEntryModePill")
        assert mode_pill is not None and mode_pill.isVisible()
        win.setWidth(960)
        delay(30)
        badge = _find(win, "entryModeBadge")
        assert badge is not None and badge.isVisible()
        bg = badge.property("background")
        assert bg is not None and float(QQmlProperty(bg, "border.width").read()) == 0.0
        _click_item(win, badge)
        mode_menu = _find(win, "headerEntryModeMenu")
        assert mode_menu is not None
        QMetaObject.invokeMethod(mode_menu, "close")
        delay(20)
        win.setWidth(1400)
        delay(30)

        # 2. B2: dual-tab aboutDialog with v0.7.0 changelog + repo copy
        about_dialog = _find(win, "aboutDialog")
        assert about_dialog is not None
        about_dialog.setProperty("tabIndex", 0)
        QMetaObject.invokeMethod(about_dialog, "open")
        delay(50)
        info_page = _find(win, "aboutInfoPage")
        changelog_page = _find(win, "aboutChangelogPage")
        assert info_page is not None and changelog_page is not None
        assert info_page.property("visible") is True
        assert changelog_page.property("visible") is False

        copy_btn = _find(win, "aboutCopyRepoBtn")
        assert copy_btn is not None
        _click_item(win, copy_btn)
        assert QApplication.clipboard().text() == "https://github.com/YukokuSuzuko/Lyria"

        tab_changelog = _find(win, "aboutTabChangelog")
        assert tab_changelog is not None
        _click_item(win, tab_changelog)
        assert about_dialog.property("tabIndex") == 1
        assert changelog_page.property("visible") is True
        QMetaObject.invokeMethod(about_dialog, "close")
        delay(30)

        # 3. B2: fourPaneAssBar collapsed by default, toggles cleanly via toggleFourPaneAssBarBtn
        ass_bar = _find(win, "fourPaneAssBar")
        fx_toggle = _find(win, "toggleFourPaneAssBarBtn")
        assert ass_bar is not None and fx_toggle is not None
        assert ass_bar.property("visible") is False
        _click_item(win, fx_toggle)
        assert ass_bar.property("visible") is True
        _click_item(win, fx_toggle)
        assert ass_bar.property("visible") is False

        # 4. B2: FrameTimeline even-row centering & follow button intact
        follow_btn = _find(win, "followCurrentButton")
        tracks = _find(win, "timelineTracks")
        assert follow_btn is not None and tracks is not None
        assert bool(follow_btn.property("checked")) is True
        timeline = tracks.parentItem()
        while timeline is not None and timeline.property("rowHeight") is None:
            timeline = timeline.parentItem()
        assert timeline is not None
        row_h = float(timeline.property("rowHeight"))
        tracks.setProperty("height", row_h * 4.0)
        delay(20)
        QMetaObject.invokeMethod(timeline, "positionIndex", Q_ARG("QVariant", 5))
        delay(30)
        cy = float(tracks.property("contentY"))
        # For rowHeight=30 and tracks.height=120 (4 even rows), offset = floor((120-30)/60)*30 = 30 -> contentY = 5*30 - 30 = 120
        assert abs(cy - 4.0 * row_h) < 1e-6

        # 5. B2 & B3: FullWidthReview -> fullCollapseFxCheck fix + AssFxStudio karaoke tab & KaraokeSyllableBar
        full_btn = _find(win, "reviewToggleFullWidthBtn")
        assert full_btn is not None
        _click_item(win, full_btn)
        delay(50)

        full_collapse = _find(win, "fullCollapseFxCheck")
        assert full_collapse is not None
        bridge.command("view.collapseFxLayers", {"collapsed": True, "scope": "fullWidth"})
        delay(20)
        assert bridge.state["view"]["collapseFxFullWidth"] is True
        bridge.command("view.collapseFxLayers", {"collapsed": False, "scope": "fullWidth"})
        delay(20)
        assert bridge.state["view"]["collapseFxFullWidth"] is False

        bridge.selected = "m5"
        bridge._changed()
        delay(30)

        karaoke_tab = _find(win, "fullFxTab_karaoke")
        assert karaoke_tab is not None
        _click_item(win, karaoke_tab)
        kbar = _find(win, "studioKaraokeBar")
        assert kbar is not None and kbar.property("visible") is True
        gen_btn = _find(win, "karaokeGenerateCueBtn")
        assert gen_btn is not None
        _click_item(win, gen_btn)
        wait_until(lambda: len(bridge._row("m5").karaoke_units) > 0, timeout_ms=3000)
        delay(40)
        assert _find(win, "karaokeUnit_0") is not None
        bound0 = _find(win, "karaokeBoundary_0")
        assert bound0 is not None
        end0_before = bridge._row("m5").karaoke_units[0]["end"]
        pt0 = bound0.mapToScene(QPointF(bound0.width() / 2, bound0.height() / 2)).toPoint()
        pt1 = pt0 + QPointF(20, 0).toPoint()
        QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, pt0)
        delay(20)
        QTest.mouseMove(win, pt1)
        delay(20)
        QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, pt1)
        delay(40)
        end0_after = bridge._row("m5").karaoke_units[0]["end"]
        assert end0_after != pytest.approx(end0_before, abs=1e-4)

        # 6. B3: ExportPage karaoke export controls
        export_btn = _find(win, "exportStageButton")
        assert export_btn is not None
        _click_item(win, export_btn)
        delay(50)
        mode_dual = _find(win, "exportKaraokeMode_furigana_dual")
        assert mode_dual is not None
        _click_item(win, mode_dual)
        assert bridge.state["settings"]["karaokeExportMode"] == "furigana_dual"
        tag_ko = _find(win, "exportKaraokeTag_ko")
        assert tag_ko is not None and tag_ko.property("visible") is True
        _click_item(win, tag_ko)
        assert bridge.state["settings"]["karaokeTag"] == "ko"

        # 7. B3: SettingsPage noWinImeCheck + syncWindowImeState integration
        win.setProperty("workspace", "settings")
        delay(40)
        ime_check = _find(win, "noWinImeCheck")
        assert ime_check is not None
        assert ime_check.property("checked") is True
        _click_item(win, ime_check)
        assert bridge.state["settings"]["noWinIme"] is False
        _click_item(win, ime_check)
        assert bridge.state["settings"]["noWinIme"] is True

        ime_calls.clear()
        bridge.syncWindowImeState(win, False)
        bridge.syncWindowImeState(win, True)
        assert len(ime_calls) >= 2
        assert ime_calls[-2][1] is True   # suspended when non-text focus
        assert ime_calls[-1][1] is False  # restored when text editing focus

        # Test Main.qml updateWindowIme() on editable text focus vs close restore
        QMetaObject.invokeMethod(win, "updateWindowIme")
        delay(20)
        assert len(ime_calls) >= 3

        relevant_warnings = [w for w in warnings if ("KaraokeSyllableBar" in w or "AssFxStudio" in w or "ExportPage" in w or "SettingsPage" in w)]
        assert not relevant_warnings, f"QML warnings: {relevant_warnings}"
    finally:
        bridge._ime_guard.set_ime_suspended = orig_guard_set
        for obj in engine.rootObjects():
            obj.close()
            obj.deleteLater()
        engine.deleteLater()
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)
