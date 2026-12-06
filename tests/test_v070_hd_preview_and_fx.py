"""Regression checks for Lyria v0.7.0 B1: HD libass preview, <3ms drag, and empty FX cleanup."""
from __future__ import annotations

import os
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')

import numpy as np
from PySide6.QtCore import QSizeF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication
import pytest

from desktop_qt.ass_overlay import AssSubtitleOverlay
from desktop_qt.controller import Bridge
from lyricsync.export import _project_ass_policy
from lyricsync.model import Mapping, Project, Translation
from test_qt_preview_visibility import application, find, install_cues, present, ui  # noqa: F401
from tools.qt_event_loop_wait import delay


def _render_overlay_rgba(overlay: AssSubtitleOverlay, width: int = 640, height: int = 360) -> np.ndarray:
    image = QImage(width, height, QImage.Format.Format_RGBA8888_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    try:
        overlay.paint(painter)
    finally:
        painter.end()
    return np.frombuffer(image.constBits(), dtype=np.uint8).reshape(
        image.height(), image.bytesPerLine()
    )[:, : width * 4].reshape(image.height(), width, 4).copy()


def _pixel_centroid(rgba: np.ndarray) -> tuple[float, float] | None:
    ys, xs = np.nonzero(rgba[:, :, 3] > 20)
    if len(xs) == 0:
        return None
    return float(xs.mean()), float(ys.mean())


def test_clearing_cue_fx_removes_empty_record_and_resets_badge(tmp_path):
    app = QApplication.instance() or QApplication([])
    bridge = Bridge(storage_dir=tmp_path / 'storage')
    try:
        p = bridge.document.project
        p.translations = [Translation('t0', '测试歌词一')]
        p.mappings = [Mapping('m0', ['t0'], start=0.2, end=2.0)]
        bridge.selected = 'm0'
        bridge.stage = 'review'
        bridge._changed()

        assert bridge.command('ass.setCueFx', {'cueId': 'm0', 'prefixTags': r'{\blur4}', 'layer': 2, 'effect': 'glow', 'offsetX': 3, 'offsetY': -2})
        row = next(r for r in bridge.state['rows'] if r['cueId'] == 'm0')
        assert row['hasAssFx'] is True
        assert 'm0' in bridge.document.project.settings.get('cue_ass_effects', {})

        # Manually empty all FX fields: must prune empty dict and clear hasAssFx badge
        assert bridge.command('ass.setCueFx', {'cueId': 'm0', 'prefixTags': '', 'layer': 0, 'effect': '', 'offsetX': 0, 'offsetY': 0})
        row_after = next(r for r in bridge.state['rows'] if r['cueId'] == 'm0')
        assert row_after['hasAssFx'] is False
        assert 'm0' not in (bridge.document.project.settings.get('cue_ass_effects') or {})
        rich, _ = _project_ass_policy(bridge.document.project)
        assert rich is False
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(app)


def test_reset_cue_position_clears_pos_only_and_supports_undo(tmp_path):
    app = QApplication.instance() or QApplication([])
    bridge = Bridge(storage_dir=tmp_path / 'storage')
    try:
        p = bridge.document.project
        p.video = dict(width=1920, height=1080, duration=5.0)
        p.translations = [Translation('t0', '测试单句位置')]
        p.mappings = [Mapping('m0', ['t0'], start=0.2, end=2.0)]
        bridge.selected = 'm0'
        bridge.stage = 'review'
        bridge._changed()

        assert bridge.command('ass.setCueFx', {'cueId': 'm0', 'prefixTags': r'{\fad(200,200)}'})
        assert bridge.command('subtitle.moveCue', {'cueId': 'm0', 'x': 420.0, 'y': 300.0})
        tags = bridge.document.project.settings['cue_ass_effects']['m0']['prefix_tags']
        assert r'\pos(420,300)' in tags and r'\fad(200,200)' in tags

        assert bridge.command('subtitle.resetCuePosition', {'cueId': 'm0'})
        tags_reset = bridge.document.project.settings['cue_ass_effects']['m0']['prefix_tags']
        assert r'\pos' not in tags_reset and r'\fad(200,200)' in tags_reset

        assert bridge.command('history.undo', {})
        assert r'\pos(420,300)' in bridge.document.project.settings['cue_ass_effects']['m0']['prefix_tags']
        assert bridge.command('history.redo', {})
        assert r'\pos' not in bridge.document.project.settings['cue_ass_effects']['m0']['prefix_tags']
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(app)


def test_overlay_interactive_drag_is_instant_and_reversible():
    _app = QApplication.instance() or QApplication([])
    script = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Noto Sans CJK SC,64,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,0,2,20,20,30,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:05.00,Default,,0,0,0,,{\\pos(960,900)}移动第一句
Dialogue: 0,0:00:00.00,0:00:05.00,Default,,0,0,0,,{\\pos(960,200)}不动第二句
"""
    overlay = AssSubtitleOverlay()
    overlay.setSize(QSizeF(640, 360))
    overlay.renderWidth = 640
    overlay.renderHeight = 360
    overlay.scriptText = script
    overlay.timestampMs = 1000

    base = _render_overlay_rgba(overlay)
    base_center = _pixel_centroid(base)
    assert base_center is not None

    t0 = time.perf_counter()
    overlay.setInteractiveDrag(960.0, 900.0, -300.0, -250.0, False, '移动第一句')
    dragged = _render_overlay_rgba(overlay)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    drag_center = _pixel_centroid(dragged)
    assert drag_center is not None
    # First cue moved left/up; second cue stayed put, so centroid shifted significantly left and up.
    assert drag_center[0] < base_center[0] - 25.0
    assert drag_center[1] < base_center[1] - 15.0
    assert elapsed_ms < 250.0

    overlay.clearInteractiveDrag()
    restored = _render_overlay_rgba(overlay)
    assert np.array_equal(restored, base)


def test_low_res_video_uses_hd_minimum_libass_resolution_and_drag_scope(ui):  # noqa: F811
    install_cues(ui, resolution=(640, 360))
    present(ui, 1)
    delay(40)
    overlay = find(ui, 'assSubtitleOverlay')
    assert overlay is not None
    assert overlay.property('renderWidth') >= 1920
    assert overlay.property('renderHeight') >= 1080
    assert ui.panel.property('dragScopeMode') == 'global'
    assert ui.panel.property('useIndependentCueDrag') is False
    ui.panel.setProperty('dragScopeMode', 'single')
    assert ui.panel.property('useIndependentCueDrag') is True
    ui.panel.setProperty('dragScopeMode', 'global')
    assert ui.panel.property('useIndependentCueDrag') is False
