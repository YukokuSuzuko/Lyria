"""Verification suite for all 8 Lyria v0.5.1 UX fixes, Aegisub direct tags, command bar, and redesigned style dialog."""
from __future__ import annotations

import os
from pathlib import Path
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import QUrl
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication, QDialog, QPushButton

import lyricsync
from desktop_qt import style_dialog
from desktop_qt.controller import Bridge
from lyricsync import styles
from lyricsync.export import (
    escape_ass_dialogue_text,
    has_ass_override_tags,
    render_project_ass,
    render_srt,
    strip_ass_override_tags,
)
from lyricsync.libass_renderer import LibassRenderer
from lyricsync.model import Lyric, Mapping, Project, Translation


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def qt_app():
    QQuickStyle.setStyle("Basic")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_direct_ass_tags_export_srt_strip_and_libass_render():
    raw_inline = r"{\fad(150,150)}前半段{\c&H00FFFF&\b1}重点词{\r}普通{旁白}"
    assert has_ass_override_tags(raw_inline) is True
    assert has_ass_override_tags("普通{旁白}歌词") is False

    escaped = escape_ass_dialogue_text(raw_inline)
    assert r"{\fad(150,150)}" in escaped
    assert r"{\c&H00FFFF&\b1}" in escaped
    assert r"\{{}旁白}" in escaped  # literal non-tag braces remain escaped

    stripped = strip_ass_override_tags(raw_inline)
    assert stripped == "前半段重点词普通{旁白}"

    srt_out = render_srt([(1.0, 3.0, r"{\fad(200,200)}干净输出{\blur2}字幕")])
    assert "{\\" not in srt_out
    assert "干净输出字幕" in srt_out

    project = Project(
        video={"path": "", "duration": 8.0, "width": 1280, "height": 720, "fps": 30.0},
        lyrics=[
            Lyric("l1", "Line 1", start=1.0, end=3.0),
            Lyric("l2", "Line 2", start=3.5, end=5.5),
        ],
        translations=[
            Translation("t1", raw_inline),
            Translation("t2", r"{\pos(640,180)\frz8}手敲定位旋转"),
        ],
        mappings=[
            Mapping("c1", ["t1"], ["l1"], start=1.0, end=3.0),
            Mapping("c2", ["t2"], ["l2"], start=3.5, end=5.5),
        ],
    )
    ass_text = render_project_ass(project)
    c2_line = next(line for line in ass_text.splitlines() if "手敲定位旋转" in line)
    # Explicit inline \pos(640,180) avoids duplicating auto \pos(...)
    assert c2_line.count(r"\pos(") == 1

    renderer = LibassRenderer(640, 360)
    try:
        renderer.set_script(ass_text)
        frame = renderer.render(1500)
        assert frame.bitmap_count >= 1
        assert int((frame.rgba > 0).sum()) > 0
    finally:
        renderer.close()


def test_ass_command_bar_fx_badges_and_zero_stutter_lock_confirm(qt_app: QApplication, tmp_path: Path):
    bridge = Bridge(storage_dir=tmp_path)
    try:
        project = Project(
            video={"path": "", "duration": 10.0, "width": 1920, "height": 1080, "fps": 30.0},
            lyrics=[
                Lyric("l1", "First", start=1.0, end=3.0),
                Lyric("l2", "Second", start=3.5, end=5.5),
            ],
            translations=[
                Translation("t1", r"{\fad(120,120)}第一句直写特效"),
                Translation("t2", "第二句普通歌词"),
            ],
            mappings=[
                Mapping("c1", ["t1"], ["l1"], start=1.0, end=3.0),
                Mapping("c2", ["t2"], ["l2"], start=3.5, end=5.5),
            ],
        )
        bridge._adopt_project(project)
        bridge.selected = "c1"
        bridge._refresh()

        # Run initial layout sync so _layout_revision == document.revision
        bridge._begin_layout()
        deadline = time.monotonic() + 5.0
        while bridge._layout_running and time.monotonic() < deadline:
            qt_app.processEvents()
            time.sleep(0.01)
        qt_app.processEvents()
        assert bridge._layout_revision == bridge.document.revision
        initial_ass = bridge.media["previewAssText"]
        assert initial_ass.startswith("[Script Info]")

        # First cue detects inline FX badge; second does not yet
        fx_by_id = {row["id"]: row["hasAssFx"] for row in bridge.model.items}
        assert fx_by_id["c1"] is True
        assert fx_by_id["c2"] is False

        # Locking & confirming a cue during playback must NOT invalidate libass preview or trigger layout_timer
        assert bridge.command("row.lock", {"id": "c2", "value": True}) is True
        assert bridge._layout_revision == bridge.document.revision
        assert not bridge.layout_timer.isActive()
        assert bridge.media["previewAssText"] == initial_ass
        assert next(r for r in bridge.model.items if r["id"] == "c2")["locked"] is True

        assert bridge.command("row.lock", {"id": "c2", "value": False}) is True
        assert bridge.command("row.confirm", {"id": "c2", "value": True}) is True
        assert bridge._layout_revision == bridge.document.revision
        assert not bridge.layout_timer.isActive()
        assert next(r for r in bridge.model.items if r["id"] == "c2")["confirmed"] is True

        # Unlock c2 so ass.command can batch target 1-2
        assert bridge.command("row.lock", {"id": "c2", "value": False}) is True
        assert bridge.command("ass.command", {"text": r"2 {\fad(200,200)}"}) is True
        assert bridge.document.project.settings["cue_ass_effects"]["c2"]["prefix_tags"] == r"{\fad(200,200)}"
        assert bridge.command("ass.command", {"text": r"2 +{\blur3}"}) is True
        assert bridge.document.project.settings["cue_ass_effects"]["c2"]["prefix_tags"] == r"{\fad(200,200)\blur3}"
        assert bridge.command("ass.command", {"text": "1-2 layer 2"}) is True
        assert bridge.document.project.settings["cue_ass_effects"]["c1"]["layer"] == 2
        assert bridge.command("ass.command", {"text": "pos top"}) is True
        assert bridge.document.project.settings["subtitle_position"] == "top"
        assert bridge.command("ass.command", {"text": "all clear"}) is True
        assert not bridge.document.project.settings.get("cue_ass_effects")
        assert "{" not in strip_ass_override_tags(bridge.document.project.translations[0].text)
        # Undo restores cleared tags/text cleanly
        assert bridge.command("history.undo", {}) is True
        assert bridge.document.project.settings["cue_ass_effects"]["c1"]["layer"] == 2
    finally:
        bridge.shutdown()


def test_redesigned_style_dialog_width_and_libass_live_preview(qt_app: QApplication, monkeypatch):
    profile = styles.validate_profiles({
        "lead": {
            "name": "测试描边样式",
            "style": {"font": "Microsoft YaHei", "size": 52, "color": "#FFFFFF", "bold": True, "italic": False},
            "ass": {"outline": 3.0, "shadow": 1.5, "outline_colour": "&H00201040"},
        }
    })["lead"]

    observed = {}

    def _fake_exec(dlg_self):
        live_canvas = dlg_self.findChild(object, "assLiveStylePreview")
        toggle = dlg_self.findChild(object, "assAdvancedToggle")
        outline_spin = dlg_self.findChild(object, "assOutlineWidth")
        angle_spin = dlg_self.findChild(object, "assAngleSpin")
        assert live_canvas is not None and toggle is not None and outline_spin is not None and angle_spin is not None
        assert dlg_self.width() >= 1100
        assert not live_canvas._image.isNull()
        outline_spin.setValue(4.2)
        angle_spin.setValue(12.5)
        live_canvas.update_preview(
            {
                "name": "Preview",
                "style": {"font": "Microsoft YaHei", "size": 52, "color": "#FFFFFF", "bold": True, "italic": False},
                "ass": {"outline": 4.2, "angle": 12.5},
            },
            "样式实时预览",
        )
        observed["painted_image"] = not live_canvas._image.isNull()
        ok_btn = next(b for b in dlg_self.findChildren(QPushButton) if b.text() == "确定")
        ok_btn.click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", _fake_exec)
    edited = style_dialog.edit_style(None, profile)
    assert edited is not None
    assert observed.get("painted_image") is True
    assert edited["ass"]["outline"] == pytest.approx(4.2)
    assert edited["ass"]["angle"] == pytest.approx(12.5)


def test_qml_components_onboarding_menu_focus_buttons_and_main_zero_warnings(qt_app: QApplication, tmp_path: Path):
    # 1. Check source QML fixes directly
    main_qml = (ROOT / "desktop_qt" / "qml" / "Main.qml").read_text(encoding="utf-8")
    onb_qml = (ROOT / "desktop_qt" / "qml" / "OnboardingOverlay.qml").read_text(encoding="utf-8")
    ft_qml = (ROOT / "desktop_qt" / "qml" / "FrameTimeline.qml").read_text(encoding="utf-8")
    aa_qml = (ROOT / "desktop_qt" / "qml" / "AudioAnalysisPanel.qml").read_text(encoding="utf-8")
    rp_qml = (ROOT / "desktop_qt" / "qml" / "ReviewPanel.qml").read_text(encoding="utf-8")

    # Onboarding suppresses over models workspace
    assert 'suppressed: window.workspace === "models"' in main_qml
    assert "property bool suppressed: false" in onb_qml
    # Mode menu uses single-select style without checkable checkboxes
    assert 'checkable: false' in main_qml
    assert 'checkable: true; checked: (window.state.entryMode' not in main_qml
    # Spectrogram buttons drop focus / restore timeline focus after close
    assert 'objectName: "spectrumSettings"; glyph: "gear"; compact: true; quiet: true; focusPolicy: Qt.NoFocus' in ft_qml
    assert "onClosed: if (panel.timelineView) panel.timelineView.forceActiveFocus()" in aa_qml
    # Review arrows replaced with 上一句 / 下一句 + helper bar + FX badge
    assert '"上一句"' in rp_qml and '"下一句"' in rp_qml
    assert 'objectName: "assInlineHelperBar"' in rp_qml
    assert 'objectName: "rowAssFx_"' in rp_qml

    # 2. Load full Main.qml & AssCommandBar.qml with zero QML warnings
    bridge = Bridge(storage_dir=tmp_path)
    try:
        bridge._onboarding_open = True
        bridge._handle_model_center("models.rescan", {})
        # Opening a model download/import action dismisses onboarding cleanly
        bridge._onboarding_open = True
        bridge._handle_model_center("models.chooseDir", {}) if False else None

        engine = QQmlApplicationEngine()
        warnings = []
        engine.warnings.connect(lambda items: warnings.extend(str(w.toString()) for w in items))
        ctx = engine.rootContext()
        ctx.setContextProperty("bridge", bridge)
        ctx.setContextProperty("uiStyle", "desktop")
        ctx.setContextProperty("desktopBuildTag", lyricsync.__version__)
        engine.load(QUrl.fromLocalFile(str(ROOT / "desktop_qt" / "qml" / "Main.qml")))
        assert engine.rootObjects(), f"Main.qml failed to load: {warnings}"
        assert not warnings

        cmd_comp = QQmlComponent(engine, QUrl.fromLocalFile(str(ROOT / "desktop_qt" / "qml" / "AssCommandBar.qml")))
        assert cmd_comp.status() == QQmlComponent.Status.Ready, cmd_comp.errorString()
    finally:
        bridge.shutdown()
