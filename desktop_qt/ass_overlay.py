"""Qt Quick transparent subtitle overlay rendered natively by libass."""
from __future__ import annotations

import math
import re

from PySide6.QtCore import Property, QRectF, QSize, Signal, Slot
from PySide6.QtGui import QImage, QPainter
from PySide6.QtQuick import QQuickPaintedItem

from lyricsync.libass_renderer import LibassNotAvailableError, LibassRenderer

_PLAY_RES_X_RE = re.compile(r'^\s*PlayResX\s*:\s*(\d+)', re.IGNORECASE | re.MULTILINE)
_PLAY_RES_Y_RE = re.compile(r'^\s*PlayResY\s*:\s*(\d+)', re.IGNORECASE | re.MULTILINE)
_ASS_TIME_RE = re.compile(r'^\s*(\d+):(\d{1,2}):(\d{1,2})[.:](\d{1,3})\s*$')
_POS_TAG_RE = re.compile(r'\\pos\s*\(\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*\)')
_MOVE_TAG_RE = re.compile(
    r'\\move\s*\(\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*,\s*'
    r'([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)(?:\s*,\s*([-+]?\d+)\s*,\s*([-+]?\d+))?\s*\)'
)
_DRAWING_TAG_RE = re.compile(r'\\p([1-9]\d*)')
_OVERRIDE_BLOCK_RE = re.compile(r'\{[^}]*\}')


def _parse_ass_time_ms(text: str) -> int | None:
    m = _ASS_TIME_RE.match(text)
    if not m:
        return None
    h, mn, s, frac = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
    ms = int(frac) * (10 if len(frac) == 2 else (100 if len(frac) == 1 else 1))
    return ((h * 3600 + mn * 60 + s) * 1000) + ms


def _fmt_coord(value: float) -> str:
    rounded = round(float(value), 2)
    if abs(rounded - round(rounded)) < 1e-6:
        return str(int(round(rounded)))
    return f'{rounded:.2f}'.rstrip('0').rstrip('.')


class AssSubtitleOverlay(QQuickPaintedItem):
    """Render current-frame ASS subtitles/effects directly via libass-9.dll."""

    availableChanged = Signal()
    enabledChanged = Signal()
    scriptTextChanged = Signal()
    timestampMsChanged = Signal()
    renderSizeChanged = Signal()
    paintedFramesChanged = Signal()
    interactiveDragChanged = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setOpaquePainting(False)
        try:
            self.setMipmap(True)
        except Exception:
            pass
        self._enabled = True
        self._available = True
        self._script_text = ''
        self._timestamp_ms = 0
        self._render_width = 0
        self._render_height = 0
        self._painted_frames = 0
        self._renderer: LibassRenderer | None = None
        self._cached_bytes: bytes = b''
        self._cached_qimage = QImage()
        self._cached_dirty_box: tuple[int, int, int, int] | None = None
        self._cached_frame_size: tuple[int, int] = (0, 0)
        self._drag_active = False
        self._drag_global = True
        self._drag_anchor_x = 0.0
        self._drag_anchor_y = 0.0
        self._drag_dx = 0.0
        self._drag_dy = 0.0
        self._drag_label = ''
        self._drag_cue_id = ''
        self.destroyed.connect(self._dispose_renderer)
        self.visibleChanged.connect(self._repaint_if_ready)
        self.widthChanged.connect(self._repaint_if_ready)
        self.heightChanged.connect(self._repaint_if_ready)

    def _sync_texture_size(self, *, in_paint: bool = False) -> None:
        if not in_paint:
            win = self.window()
            if not self.isVisible() or win is None or not win.isVisible():
                return
        rw = self._render_width if self._render_width > 0 else max(0, int(round(self.width())))
        rh = self._render_height if self._render_height > 0 else max(0, int(round(self.height())))
        if rw > 0 and rh > 0:
            target = QSize(rw, rh)
            try:
                if self.textureSize() != target:
                    self.setTextureSize(target)
            except Exception:
                pass

    def _repaint_if_ready(self) -> None:
        self._sync_texture_size()
        if self.isVisible() and self._enabled and self._script_text.strip() and self.width() > 0 and self.height() > 0:
            self.update()

    def _dispose_renderer(self) -> None:
        rend = getattr(self, '_renderer', None)
        self._renderer = None
        if rend is not None:
            try:
                rend.close()
            except Exception:
                pass

    def _ensure_renderer(self, width: int, height: int) -> LibassRenderer | None:
        if not self._available:
            return None
        if self._renderer is None:
            try:
                self._renderer = LibassRenderer(max(1, width), max(1, height))
            except (LibassNotAvailableError, OSError):
                self._available = False
                self.availableChanged.emit()
                return None
        return self._renderer

    @Property(bool, notify=availableChanged)
    def available(self) -> bool:
        return self._available

    @Property(bool, notify=enabledChanged)
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        flag = bool(value)
        if flag == self._enabled:
            return
        self._enabled = flag
        self.enabledChanged.emit()
        self.update()

    @Property(str, notify=scriptTextChanged)
    def scriptText(self) -> str:
        return self._script_text

    @scriptText.setter
    def scriptText(self, value: str) -> None:
        text = str(value or '')
        if text == self._script_text:
            return
        self._script_text = text
        self._cached_qimage = QImage()
        self.scriptTextChanged.emit()
        self.update()

    @Property(int, notify=timestampMsChanged)
    def timestampMs(self) -> int:
        return self._timestamp_ms

    @timestampMs.setter
    def timestampMs(self, value: int) -> None:
        ms = max(0, int(value or 0))
        if ms == self._timestamp_ms:
            return
        self._timestamp_ms = ms
        self.timestampMsChanged.emit()
        if self._enabled and self._script_text:
            self.update()

    @Property(int, notify=renderSizeChanged)
    def renderWidth(self) -> int:
        return self._render_width

    @renderWidth.setter
    def renderWidth(self, value: int) -> None:
        w = max(0, int(value or 0))
        if w == self._render_width:
            return
        self._render_width = w
        self._cached_qimage = QImage()
        self._sync_texture_size()
        self.renderSizeChanged.emit()
        self.update()

    @Property(int, notify=renderSizeChanged)
    def renderHeight(self) -> int:
        return self._render_height

    @renderHeight.setter
    def renderHeight(self, value: int) -> None:
        h = max(0, int(value or 0))
        if h == self._render_height:
            return
        self._render_height = h
        self._cached_qimage = QImage()
        self._sync_texture_size()
        self.renderSizeChanged.emit()
        self.update()

    @Property(int, notify=paintedFramesChanged)
    def paintedFrames(self) -> int:
        return self._painted_frames

    @Property(bool, notify=interactiveDragChanged)
    def interactiveDragging(self) -> bool:
        return self._drag_active

    @Slot(float, float, float, float, bool, str)
    @Slot(float, float, float, float, bool, str, str)
    def setInteractiveDrag(
        self,
        anchor_x: float,
        anchor_y: float,
        dx_script: float,
        dy_script: float,
        is_global: bool = False,
        target_label: str = '',
        target_cue_id: str = '',
    ) -> None:
        """Apply in-memory coordinate overrides on active ASS events (<3ms live preview)."""
        ax = float(anchor_x) if math.isfinite(float(anchor_x)) else 0.0
        ay = float(anchor_y) if math.isfinite(float(anchor_y)) else 0.0
        dx = float(dx_script) if math.isfinite(float(dx_script)) else 0.0
        dy = float(dy_script) if math.isfinite(float(dy_script)) else 0.0
        lbl = str(target_label or '').strip()
        cid = str(target_cue_id or '').strip()
        was_active = self._drag_active
        self._drag_active = True
        self._drag_global = bool(is_global)
        self._drag_anchor_x = ax
        self._drag_anchor_y = ay
        self._drag_dx = dx
        self._drag_dy = dy
        self._drag_label = lbl
        self._drag_cue_id = cid
        self._cached_qimage = QImage()
        self._cached_dirty_box = None
        if not was_active:
            self.interactiveDragChanged.emit()
        if self._enabled and self._script_text.strip():
            self.update()

    @Slot()
    def clearInteractiveDrag(self) -> None:
        if not self._drag_active and self._drag_dx == 0.0 and self._drag_dy == 0.0:
            return
        self._drag_active = False
        self._drag_dx = 0.0
        self._drag_dy = 0.0
        self._drag_label = ''
        self._drag_cue_id = ''
        self._cached_qimage = QImage()
        self._cached_dirty_box = None
        self.interactiveDragChanged.emit()
        if self._enabled and self._script_text.strip():
            self.update()

    def _effective_script(self) -> str:
        script = self._script_text
        if not self._drag_active or (abs(self._drag_dx) < 1e-4 and abs(self._drag_dy) < 1e-4):
            return script
        mx = _PLAY_RES_X_RE.search(script)
        my = _PLAY_RES_Y_RE.search(script)
        res_x = float(mx.group(1)) if mx else 1920.0
        res_y = float(my.group(1)) if my else 1080.0
        default_ax = self._drag_anchor_x if self._drag_anchor_x > -400.0 else res_x * 0.5
        default_ay = self._drag_anchor_y if self._drag_anchor_y > -400.0 else res_y * 0.9
        dx = self._drag_dx
        dy = self._drag_dy
        ts_ms = self._timestamp_ms
        lines = script.splitlines(keepends=True)
        changed = False
        for i, line in enumerate(lines):
            if not line.startswith('Dialogue:'):
                continue
            parts = line.split(',', 9)
            if len(parts) < 10:
                continue
            start_ms = _parse_ass_time_ms(parts[1])
            end_ms = _parse_ass_time_ms(parts[2])
            if start_ms is None or end_ms is None or not (start_ms - 50 <= ts_ms <= end_ms + 50):
                continue
            text = parts[9]
            is_drawing = bool(_DRAWING_TAG_RE.search(text))
            if self._drag_global and is_drawing:
                continue
            m_pos = _POS_TAG_RE.search(text)
            m_move = _MOVE_TAG_RE.search(text) if not m_pos else None
            if not self._drag_global:
                eff_field = parts[8].strip()
                has_cue_tags = ('lyria-cue:' in eff_field or 'lyria-glow:' in eff_field)
                matched = False
                if self._drag_cue_id and has_cue_tags:
                    tokens = [tok.strip() for tok in eff_field.split(';') if tok.strip()]
                    want_cue = f'lyria-cue:{self._drag_cue_id}'
                    want_glow = f'lyria-glow:{self._drag_cue_id}'
                    if want_cue in tokens or want_glow in tokens:
                        matched = True
                elif not (self._drag_cue_id and 'lyria-cue:' in script):
                    if m_pos:
                        px, py = float(m_pos.group(1)), float(m_pos.group(2))
                        if math.hypot(px - self._drag_anchor_x, py - self._drag_anchor_y) <= 28.0:
                            matched = True
                    elif m_move:
                        px, py = float(m_move.group(1)), float(m_move.group(2))
                        if math.hypot(px - self._drag_anchor_x, py - self._drag_anchor_y) <= 28.0:
                            matched = True
                    elif not is_drawing:
                        plain = _OVERRIDE_BLOCK_RE.sub('', text).replace('\\N', '\n').replace('\\n', '\n').strip()
                        if not self._drag_label or self._drag_label in plain or plain.startswith(self._drag_label[:8]):
                            matched = True
                if not matched:
                    continue
            if m_pos:
                nx = float(m_pos.group(1)) + dx
                ny = float(m_pos.group(2)) + dy
                new_text = text[:m_pos.start()] + f'\\pos({_fmt_coord(nx)},{_fmt_coord(ny)})' + text[m_pos.end():]
            elif m_move:
                nx1 = float(m_move.group(1)) + dx
                ny1 = float(m_move.group(2)) + dy
                nx2 = float(m_move.group(3)) + dx
                ny2 = float(m_move.group(4)) + dy
                tail = f',{m_move.group(5)},{m_move.group(6)}' if m_move.group(5) is not None else ''
                new_text = text[:m_move.start()] + f'\\move({_fmt_coord(nx1)},{_fmt_coord(ny1)},{_fmt_coord(nx2)},{_fmt_coord(ny2)}{tail})' + text[m_move.end():]
            else:
                tag = f'\\pos({_fmt_coord(default_ax + dx)},{_fmt_coord(default_ay + dy)})'
                stripped = text.lstrip()
                lead = len(text) - len(stripped)
                if stripped.startswith('{'):
                    new_text = text[:lead + 1] + tag + text[lead + 1:]
                else:
                    new_text = '{' + tag + '}' + text
            parts[9] = new_text
            lines[i] = ','.join(parts)
            changed = True
        return ''.join(lines) if changed else script

    def paint(self, painter: QPainter) -> None:
        if not self._enabled or not self._script_text.strip() or self.width() <= 0 or self.height() <= 0:
            return
        win = self.window()
        if win is not None and win.isVisible():
            self._sync_texture_size(in_paint=True)
        rw = self._render_width if self._render_width > 0 else max(1, int(round(self.width())))
        rh = self._render_height if self._render_height > 0 else max(1, int(round(self.height())))
        renderer = self._ensure_renderer(rw, rh)
        if renderer is None:
            return

        renderer.set_frame_size(rw, rh)
        try:
            script_changed = renderer.set_script(self._effective_script())
        except ValueError:
            return

        frame = renderer.render(self._timestamp_ms)
        if frame.changed or script_changed or (self._cached_qimage.isNull() and frame.bitmap_count > 0):
            if frame.bitmap_count == 0 or frame.dirty_box is None:
                self._cached_bytes = b''
                self._cached_qimage = QImage()
                self._cached_dirty_box = None
                self._cached_frame_size = (frame.width, frame.height)
            else:
                x0, y0, x1, y1 = frame.dirty_box
                sub = frame.rgba[y0:y1, x0:x1]
                if not sub.flags['C_CONTIGUOUS']:
                    import numpy as np
                    sub = np.ascontiguousarray(sub)
                self._cached_bytes = b''
                self._cached_qimage = QImage(
                    sub.data,
                    x1 - x0,
                    y1 - y0,
                    int(sub.strides[0]),
                    QImage.Format.Format_RGBA8888_Premultiplied,
                ).copy()
                self._cached_dirty_box = (x0, y0, x1, y1)
                self._cached_frame_size = (max(1, frame.width), max(1, frame.height))

        if not self._cached_qimage.isNull():
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            if self._cached_dirty_box is not None and self._cached_frame_size[0] > 0 and self._cached_frame_size[1] > 0:
                x0, y0, x1, y1 = self._cached_dirty_box
                sx = self.width() / float(self._cached_frame_size[0])
                sy = self.height() / float(self._cached_frame_size[1])
                painter.drawImage(
                    QRectF(x0 * sx, y0 * sy, (x1 - x0) * sx, (y1 - y0) * sy),
                    self._cached_qimage,
                )
            else:
                painter.drawImage(QRectF(0.0, 0.0, self.width(), self.height()), self._cached_qimage)

        self._painted_frames += 1
        self.paintedFramesChanged.emit()
