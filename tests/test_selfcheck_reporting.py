"""Exercise startup failure reporting via the supported Qt entry point."""
import json
import sys
import threading

import pytest

import app_qt
from desktop_qt import diagnostics


@pytest.mark.parametrize('self_check', [True, False], ids=['self-check', 'regular-gui'])
def test_failed_qt_startup_records_failure_and_returns_nonzero(tmp_path, monkeypatch, self_check):
    target = tmp_path / 'selfcheck.json'
    storage = tmp_path / 'profile'
    error = RuntimeError('synthetic native failure with sensitive input')
    displayed = []

    def fail(args, store, hooks):
        assert bool(args.self_check) is self_check
        raise error

    monkeypatch.setattr(app_qt, '_run_application', fail)
    monkeypatch.setattr(diagnostics, 'show_startup_failure', lambda exc, store: displayed.append((exc, store.path)))
    argv = ['--storage-dir', str(storage)]
    if self_check:
        argv.extend(['--self-check', str(target)])
    prior_hooks = sys.excepthook, threading.excepthook
    assert app_qt.main(argv) == 2
    assert (sys.excepthook, threading.excepthook) == prior_hooks
    assert not target.exists(), 'a failed startup must not leave a success report'
    [(observed, path)] = displayed
    assert observed is error
    assert path.parent == storage / 'diagnostics'
    content = path.read_text(encoding='utf8')
    events = [json.loads(line) for line in content.splitlines()]
    assert [event['event'] for event in events] == ['session-start', 'startup-failed', 'session-end']
    assert events[1]['error_type'] == 'RuntimeError'
    assert events[1]['code'] == 'internal_error'
    assert str(error) not in content  # diagnostics may be shared; no user payload
