"""Qt Quick transparent subtitle overlay rendered natively by libass."""
from __future__ import annotations

from PySide6.QtCore import Property, QRectF, Signal
from PySide6.QtGui import QImage, QPainter
from PySide6.QtQuick import QQuickPaintedItem

from lyricsync.libass_renderer import LibassNotAvailableError, LibassRenderer


class AssSubtitleOverlay(QQuickPaintedItem):
    """Render current-frame ASS subtitles/effects directly via libass-9.dll."""

    availableChanged = Signal()
    enabledChanged = Signal()
    scriptTextChanged = Signal()
    timestampMsChanged = Signal()
    renderSizeChanged = Signal()
    paintedFramesChanged = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setOpaquePainting(False)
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
        self.destroyed.connect(self._dispose_renderer)
        self.visibleChanged.connect(self._repaint_if_ready)
        self.widthChanged.connect(self._repaint_if_ready)
        self.heightChanged.connect(self._repaint_if_ready)

    def _repaint_if_ready(self) -> None:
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
        self.renderSizeChanged.emit()
        self.update()

    @Property(int, notify=paintedFramesChanged)
    def paintedFrames(self) -> int:
        return self._painted_frames

    def paint(self, painter: QPainter) -> None:
        if not self._enabled or not self._script_text.strip() or self.width() <= 0 or self.height() <= 0:
            return
        rw = self._render_width if self._render_width > 0 else max(1, int(round(self.width())))
        rh = self._render_height if self._render_height > 0 else max(1, int(round(self.height())))
        renderer = self._ensure_renderer(rw, rh)
        if renderer is None:
            return

        renderer.set_frame_size(rw, rh)
        try:
            script_changed = renderer.set_script(self._script_text)
        except ValueError:
            return

        frame = renderer.render(self._timestamp_ms)
        if frame.changed or script_changed or self._cached_qimage.isNull():
            if frame.bitmap_count == 0:
                self._cached_bytes = b''
                self._cached_qimage = QImage()
            else:
                self._cached_bytes = b''
                self._cached_qimage = QImage(
                    frame.rgba.data,
                    frame.width,
                    frame.height,
                    int(frame.rgba.strides[0]),
                    QImage.Format.Format_RGBA8888_Premultiplied,
                ).copy()

        if not self._cached_qimage.isNull():
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage(QRectF(0.0, 0.0, self.width(), self.height()), self._cached_qimage)

        self._painted_frames += 1
        self.paintedFramesChanged.emit()
