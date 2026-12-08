"""Native libass ctypes renderer producing premultiplied RGBA overlays for Lyria."""
from __future__ import annotations

import ctypes
from ctypes import CFUNCTYPE, POINTER, Structure, byref, c_char_p, c_int, c_longlong, c_size_t, c_uint8, c_uint32, c_void_p
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import sys

import numpy as np


_ASS_FONTPROVIDER_AUTODETECT = 1


class LibassNotAvailableError(RuntimeError):
    """Raised when the native libass-9.dll runtime cannot be located or loaded."""


class _AssImage(Structure):
    pass


_AssImage._fields_ = [
    ('w', c_int),
    ('h', c_int),
    ('stride', c_int),
    ('bitmap', POINTER(c_uint8)),
    ('color', c_uint32),
    ('dst_x', c_int),
    ('dst_y', c_int),
    ('next', POINTER(_AssImage)),
    ('type', c_int),
]

_MSG_CALLBACK = CFUNCTYPE(None, c_int, c_char_p, c_void_p, c_void_p)


@dataclass(frozen=True)
class AssRenderFrame:
    """Premultiplied RGBA overlay frame produced by libass."""

    width: int
    height: int
    rgba: np.ndarray
    changed: bool
    bitmap_count: int
    premultiplied: bool = True
    dirty_box: tuple[int, int, int, int] | None = None


_DLL_DIR_COOKIES: list[object] = []
_LIB_CACHE: tuple[Path, ctypes.CDLL] | None = None


def _candidate_resource_roots() -> list[Path]:
    roots: list[Path] = []
    env_dir = os.environ.get('LYRIA_LIBASS_DIR')
    if env_dir:
        roots.append(Path(env_dir))
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        roots.append(Path(meipass) / 'resources' / 'libass')
    src_root = Path(__file__).resolve().parents[1]
    roots.append(src_root / 'resources' / 'libass')
    if getattr(sys, 'frozen', False):
        exe_dir = Path(sys.executable).resolve().parent
        roots.append(exe_dir / '_internal' / 'resources' / 'libass')
        roots.append(exe_dir / '_internal' / 'resources')
        roots.append(exe_dir / 'resources' / 'libass')
    return roots


def find_libass_dll() -> Path:
    """Locate libass-9.dll across source and frozen distributions."""
    for folder in _candidate_resource_roots():
        candidate = folder if folder.name.lower().endswith('.dll') else folder / 'libass-9.dll'
        if candidate.is_file():
            return candidate
    raise LibassNotAvailableError('未找到原生 libass-9.dll 运行库。')


def find_fonts_dir() -> Path | None:
    """Locate bundled fallback fonts directory if available."""
    meipass = getattr(sys, '_MEIPASS', None)
    candidates = []
    if meipass:
        candidates.append(Path(meipass) / 'resources' / 'fonts')
    candidates.append(Path(__file__).resolve().parents[1] / 'resources' / 'fonts')
    if getattr(sys, 'frozen', False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / '_internal' / 'resources' / 'fonts')
        candidates.append(exe_dir / 'resources' / 'fonts')
    for path in candidates:
        if path.is_dir():
            return path
    return None


def _load_libass() -> tuple[Path, ctypes.CDLL]:
    global _LIB_CACHE
    if _LIB_CACHE is not None:
        return _LIB_CACHE

    dll_path = find_libass_dll()
    dll_dir = str(dll_path.parent)
    if hasattr(os, 'add_dll_directory'):
        parent_res = dll_path.parent.parent
        if dll_path.parent.name.lower() == 'libass' and ((parent_res / 'ffmpeg.exe').is_file() or parent_res.name.lower() == 'resources'):
            _DLL_DIR_COOKIES.append(os.add_dll_directory(str(parent_res)))
        _DLL_DIR_COOKIES.append(os.add_dll_directory(dll_dir))
    try:
        lib = ctypes.CDLL(str(dll_path))
    except OSError as exc:
        raise LibassNotAvailableError(f'加载 libass 动态库失败：{exc}') from exc

    lib.ass_library_version.restype = c_int
    lib.ass_library_init.restype = c_void_p
    lib.ass_library_done.argtypes = [c_void_p]
    lib.ass_library_done.restype = None

    lib.ass_set_fonts_dir.argtypes = [c_void_p, c_char_p]
    lib.ass_set_fonts_dir.restype = None
    lib.ass_set_extract_fonts.argtypes = [c_void_p, c_int]
    lib.ass_set_extract_fonts.restype = None
    lib.ass_set_message_cb.argtypes = [c_void_p, _MSG_CALLBACK, c_void_p]
    lib.ass_set_message_cb.restype = None

    lib.ass_renderer_init.argtypes = [c_void_p]
    lib.ass_renderer_init.restype = c_void_p
    lib.ass_renderer_done.argtypes = [c_void_p]
    lib.ass_renderer_done.restype = None

    lib.ass_set_frame_size.argtypes = [c_void_p, c_int, c_int]
    lib.ass_set_frame_size.restype = None
    lib.ass_set_storage_size.argtypes = [c_void_p, c_int, c_int]
    lib.ass_set_storage_size.restype = None
    lib.ass_set_fonts.argtypes = [c_void_p, c_char_p, c_char_p, c_int, c_char_p, c_int]
    lib.ass_set_fonts.restype = None

    lib.ass_read_memory.argtypes = [c_void_p, c_char_p, c_size_t, c_char_p]
    lib.ass_read_memory.restype = c_void_p
    lib.ass_free_track.argtypes = [c_void_p]
    lib.ass_free_track.restype = None

    lib.ass_render_frame.argtypes = [c_void_p, c_void_p, c_longlong, POINTER(c_int)]
    lib.ass_render_frame.restype = POINTER(_AssImage)

    _LIB_CACHE = (dll_path, lib)
    return _LIB_CACHE


class LibassRenderer:
    """Stateful native ASS frame renderer backed by libass-9.dll and numpy."""

    def __init__(
        self,
        width: int = 1920,
        height: int = 1080,
        *,
        fonts_dir: str | Path | None = None,
        default_font_family: str = 'Microsoft YaHei',
    ) -> None:
        self._dll_path, self._lib = _load_libass()
        self._closed = False
        self._library: int | None = None
        self._renderer: int | None = None
        self._track: int | None = None
        self._script_digest = ''
        self._width = 0
        self._height = 0
        self._last_frame: AssRenderFrame | None = None
        self._canvas_u8: np.ndarray | None = None
        self._prev_dirty_box: tuple[int, int, int, int] | None = None
        self._messages: list[str] = []

        # Keep callback alive as an instance attribute so ctypes never collects it.
        def _on_msg(level: int, fmt: bytes, _args: int, _data: int) -> None:
            if level <= 2 and fmt:
                try:
                    self._messages.append(fmt.decode('utf-8', errors='replace'))
                except Exception:
                    pass

        self._msg_cb = _MSG_CALLBACK(_on_msg)

        lib_ptr = self._lib.ass_library_init()
        if not lib_ptr:
            raise LibassNotAvailableError('ass_library_init 初始化失败。')
        self._library = lib_ptr
        self._lib.ass_set_message_cb(lib_ptr, self._msg_cb, None)
        self._lib.ass_set_extract_fonts(lib_ptr, 1)

        resolved_fonts_dir = Path(fonts_dir) if fonts_dir is not None else find_fonts_dir()
        fallback_font_file: Path | None = None
        if resolved_fonts_dir is not None and resolved_fonts_dir.is_dir():
            self._lib.ass_set_fonts_dir(lib_ptr, str(resolved_fonts_dir).encode('utf-8'))
            for ext in ('*.otf', '*.ttf', '*.ttc'):
                found = sorted(resolved_fonts_dir.glob(ext))
                if found:
                    fallback_font_file = found[0]
                    break

        rend_ptr = self._lib.ass_renderer_init(lib_ptr)
        if not rend_ptr:
            self.close()
            raise LibassNotAvailableError('ass_renderer_init 初始化失败。')
        self._renderer = rend_ptr

        font_path_bytes = str(fallback_font_file).encode('utf-8') if fallback_font_file else None
        self._lib.ass_set_fonts(
            rend_ptr,
            font_path_bytes,
            default_font_family.encode('utf-8'),
            _ASS_FONTPROVIDER_AUTODETECT,
            None,
            1,
        )
        self.set_frame_size(width, height)

    @property
    def version(self) -> int:
        return int(self._lib.ass_library_version())

    @property
    def dll_path(self) -> Path:
        return self._dll_path

    def set_frame_size(self, width: int, height: int) -> None:
        self._ensure_open()
        if type(width) is not int or type(height) is not int or width < 1 or height < 1:
            raise ValueError('渲染画布宽高必须为正整数。')
        if width == self._width and height == self._height:
            return
        self._width = width
        self._height = height
        self._lib.ass_set_frame_size(self._renderer, width, height)
        self._lib.ass_set_storage_size(self._renderer, width, height)
        self._last_frame = None
        self._canvas_u8 = None
        self._prev_dirty_box = None

    def set_script(self, ass_text: str) -> bool:
        self._ensure_open()
        if not isinstance(ass_text, str):
            raise ValueError('ASS 脚本文本必须为字符串。')
        raw = ass_text.encode('utf-8')
        digest = hashlib.sha256(raw).hexdigest()
        if digest == self._script_digest and self._track is not None:
            return False

        new_track = self._lib.ass_read_memory(self._library, raw, len(raw), b'UTF-8')
        if not new_track:
            raise ValueError('libass 解析 ASS 脚本失败。')

        if self._track is not None:
            self._lib.ass_free_track(self._track)
        self._track = new_track
        self._script_digest = digest
        self._last_frame = None
        return True

    def render(self, time_ms: int) -> AssRenderFrame:
        self._ensure_open()
        if type(time_ms) is not int or time_ms < 0:
            raise ValueError('渲染时间戳 time_ms 必须为非负整数毫秒。')
        if self._track is None:
            empty = np.zeros((self._height, self._width, 4), dtype=np.uint8)
            return AssRenderFrame(self._width, self._height, empty, changed=False, bitmap_count=0)

        detect_change = c_int(0)
        head = self._lib.ass_render_frame(
            self._renderer,
            self._track,
            c_longlong(time_ms),
            byref(detect_change),
        )
        if detect_change.value == 0 and self._last_frame is not None:
            return AssRenderFrame(
                width=self._last_frame.width,
                height=self._last_frame.height,
                rgba=self._last_frame.rgba,
                changed=False,
                bitmap_count=self._last_frame.bitmap_count,
                dirty_box=self._last_frame.dirty_box,
            )

        if not head:
            if self._canvas_u8 is None or self._canvas_u8.shape != (self._height, self._width, 4):
                self._canvas_u8 = np.zeros((self._height, self._width, 4), dtype=np.uint8)
            elif self._prev_dirty_box is not None:
                px0, py0, px1, py1 = self._prev_dirty_box
                self._canvas_u8[py0:py1, px0:px1] = 0
            self._prev_dirty_box = None
            frame = AssRenderFrame(self._width, self._height, self._canvas_u8, changed=True, bitmap_count=0, dirty_box=None)
            self._last_frame = frame
            return frame

        # First pass: collect clipped visible glyph patches and compute tight dirty bounding box
        patches = []
        bitmap_count = 0
        min_x = self._width
        min_y = self._height
        max_x = 0
        max_y = 0
        cur = head
        while cur:
            img = cur.contents
            bitmap_count += 1
            if img.w > 0 and img.h > 0 and img.stride >= img.w:
                opacity = 255 - (img.color & 0xFF)
                if opacity > 0:
                    x0 = max(0, img.dst_x)
                    y0 = max(0, img.dst_y)
                    x1 = min(self._width, img.dst_x + img.w)
                    y1 = min(self._height, img.dst_y + img.h)
                    if x1 > x0 and y1 > y0:
                        if x0 < min_x: min_x = x0
                        if y0 < min_y: min_y = y0
                        if x1 > max_x: max_x = x1
                        if y1 > max_y: max_y = y1
                        patches.append((
                            img.bitmap, img.h, img.stride, img.color, opacity,
                            x0, y0, x1, y1,
                            x0 - img.dst_x, y0 - img.dst_y, x1 - img.dst_x, y1 - img.dst_y,
                        ))
            cur = img.next

        if self._canvas_u8 is None or self._canvas_u8.shape != (self._height, self._width, 4):
            self._canvas_u8 = np.zeros((self._height, self._width, 4), dtype=np.uint8)
            self._prev_dirty_box = None
        elif self._prev_dirty_box is not None:
            px0, py0, px1, py1 = self._prev_dirty_box
            self._canvas_u8[py0:py1, px0:px1] = 0

        if not patches:
            self._prev_dirty_box = None
            frame = AssRenderFrame(
                width=self._width, height=self._height, rgba=self._canvas_u8,
                changed=True, bitmap_count=bitmap_count, dirty_box=None,
            )
            self._last_frame = frame
            return frame

        # Composite strictly inside the active subtitle bounding box (90-97% less pixel math & zero 33MB allocs)
        roi_h = max_y - min_y
        roi_w = max_x - min_x
        roi = np.zeros((roi_h, roi_w, 4), dtype=np.float32)
        for bitmap_ptr, bh, bstride, color, opacity, x0, y0, x1, y1, sx0, sy0, sx1, sy1 in patches:
            total_bytes = bstride * bh
            raw_buf = ctypes.cast(bitmap_ptr, POINTER(c_uint8 * total_bytes)).contents
            bmp = np.frombuffer(raw_buf, dtype=np.uint8).reshape((bh, bstride))
            alpha_patch = bmp[sy0:sy1, sx0:sx1].astype(np.float32)
            k = (alpha_patch * float(opacity)) * (1.0 / 65025.0)

            r = float((color >> 24) & 0xFF)
            g = float((color >> 16) & 0xFF)
            b = float((color >> 8) & 0xFF)

            dst = roi[y0 - min_y:y1 - min_y, x0 - min_x:x1 - min_x]
            inv_k = 1.0 - k[:, :, None]
            dst *= inv_k
            dst[:, :, 0] += k * r
            dst[:, :, 1] += k * g
            dst[:, :, 2] += k * b
            dst[:, :, 3] += k * 255.0

        self._canvas_u8[min_y:max_y, min_x:max_x] = np.clip(np.rint(roi), 0.0, 255.0).astype(np.uint8)
        dirty = (min_x, min_y, max_x, max_y)
        self._prev_dirty_box = dirty
        frame = AssRenderFrame(
            width=self._width,
            height=self._height,
            rgba=self._canvas_u8,
            changed=True,
            bitmap_count=bitmap_count,
            dirty_box=dirty,
        )
        self._last_frame = frame
        return frame

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._track is not None:
                self._lib.ass_free_track(self._track)
                self._track = None
            if self._renderer is not None:
                self._lib.ass_renderer_done(self._renderer)
                self._renderer = None
            if self._library is not None:
                self._lib.ass_library_done(self._library)
                self._library = None
        finally:
            self._last_frame = None
            self._canvas_u8 = None
            self._prev_dirty_box = None
            self._script_digest = ''

    def _ensure_open(self) -> None:
        if self._closed or self._library is None or self._renderer is None:
            raise RuntimeError('LibassRenderer 已关闭。')

    def __enter__(self) -> LibassRenderer:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass
