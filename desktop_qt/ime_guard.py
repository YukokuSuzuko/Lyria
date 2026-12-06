"""Zero-dependency native Windows IME guard (noWinIME) via imm32.dll."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys


def _load_imm32():
    if sys.platform != 'win32':
        return None
    try:
        imm = ctypes.WinDLL('imm32', use_last_error=True)
        imm.ImmGetContext.argtypes = [wintypes.HWND]
        imm.ImmGetContext.restype = wintypes.HANDLE
        imm.ImmAssociateContext.argtypes = [wintypes.HWND, wintypes.HANDLE]
        imm.ImmAssociateContext.restype = wintypes.HANDLE
        imm.ImmReleaseContext.argtypes = [wintypes.HWND, wintypes.HANDLE]
        imm.ImmReleaseContext.restype = wintypes.BOOL
        return imm
    except Exception:
        return None


def _load_is_window():
    if sys.platform != 'win32':
        return None
    try:
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        user32.IsWindow.argtypes = [wintypes.HWND]
        user32.IsWindow.restype = wintypes.BOOL
        return user32.IsWindow
    except Exception:
        return None


class WindowsImeGuard:
    """Suspend/restore native Windows IME association cleanly across focus scopes."""

    def __init__(self, imm_lib=None) -> None:
        self._imm = imm_lib if imm_lib is not None else _load_imm32()
        self._real_win32 = (imm_lib is None and self._imm is not None)
        self._is_window = _load_is_window() if self._real_win32 else None
        self._saved_himc: dict[int, int] = {}
        self._suspended_hwnds: set[int] = set()

    def _can_call_win32(self, handle: int) -> bool:
        if self._imm is None:
            return False
        if not self._real_win32:
            return True
        try:
            from PySide6.QtGui import QGuiApplication
            app = QGuiApplication.instance()
            if app is not None and QGuiApplication.platformName() != 'windows':
                return False
        except Exception:
            pass
        if self._is_window is None:
            return False
        try:
            return bool(self._is_window(wintypes.HWND(handle)))
        except Exception:
            return False

    @property
    def available(self) -> bool:
        return self._imm is not None

    def is_suspended(self, hwnd: int) -> bool:
        return int(hwnd or 0) in self._suspended_hwnds

    def set_ime_suspended(self, hwnd: int, suspended: bool) -> bool:
        handle = int(hwnd or 0)
        if handle <= 0:
            return False
        want = bool(suspended)
        if want:
            if handle in self._suspended_hwnds:
                return True
            if self._can_call_win32(handle):
                try:
                    prev = self._imm.ImmAssociateContext(wintypes.HWND(handle), None)
                    if prev:
                        self._saved_himc[handle] = int(prev)
                except Exception:
                    return False
            self._suspended_hwnds.add(handle)
            return True

        if handle not in self._suspended_hwnds:
            return False
        saved = self._saved_himc.pop(handle, None)
        self._suspended_hwnds.discard(handle)
        if saved and self._can_call_win32(handle):
            try:
                self._imm.ImmAssociateContext(wintypes.HWND(handle), wintypes.HANDLE(saved))
            except Exception:
                return False
        return True

    def restore_all(self) -> None:
        for handle in list(self._suspended_hwnds):
            self.set_ime_suspended(handle, False)
