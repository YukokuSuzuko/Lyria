"""Shared final teardown for an application's complete Tk interpreter."""
import functools
import os
from pathlib import Path
import sys
import time
import tkinter as tk


def _ensure_windows_tk_env():
    """Ensure portable Windows Python finds bundled Tcl/Tk init scripts."""
    if os.name != 'nt':
        return
    base = Path(sys.base_prefix)
    for key, rel in (('TCL_LIBRARY', ('tcl', 'tcl8.6', 'init.tcl')),
                     ('TK_LIBRARY', ('tcl', 'tk8.6', 'tk.tcl'))):
        if os.environ.get(key):
            continue
        candidate = base.joinpath(*rel)
        if candidate.is_file():
            os.environ[key] = os.path.normpath(str(candidate.parent))


def _install_windows_tk_retry():
    """Retry transient Windows Tcl script locking on tk.Tk() initialization."""
    if os.name != 'nt':
        return
    if getattr(tk.Tk.__init__, '_lyria_tk_retry', False):
        return
    original_init = tk.Tk.__init__

    @functools.wraps(original_init)
    def _wrapped_init(self, *args, **kwargs):
        last_exc = None
        for attempt in range(4):
            _ensure_windows_tk_env()
            try:
                return original_init(self, *args, **kwargs)
            except tk.TclError as exc:
                last_exc = exc
                msg = str(exc).lower()
                if not any(tok in msg for tok in ('.tcl', 'tcl_findlibrary', 'no such file')) or attempt >= 3:
                    raise
                time.sleep(0.08)
        if last_exc is not None:
            raise last_exc

    _wrapped_init._lyria_tk_retry = True
    tk.Tk.__init__ = _wrapped_init


_ensure_windows_tk_env()
_install_windows_tk_retry()


def destroy_root(root):
    """Cancel timers without deleting commands owned by child widgets.

    Tkinter's root.after_cancel() also unregisters a Python command, even when
    another widget registered it. That widget would delete it a second time
    during destroy(). Cancel only the Tcl timers here; each widget retains its
    command registrations until root.destroy() disposes of the widget tree.
    This function is for final teardown, not pausing an active application.
    """
    for job in root.tk.call('after', 'info'):
        root.tk.call('after', 'cancel', job)
    root.destroy()
