"""Offscreen desktop regressions for manual editing and session recovery."""
from pathlib import Path
import pytest

from tests.test_qt_preview_visibility import (
    application, ui, delay, find, install_cues, present, wait_until,
)
from desktop_qt.controller import Bridge
from desktop_qt.shortcut_registry import resolve_shortcuts
from desktop_qt.session_recovery import RecoveryNotice
from lyricsync.model import Mapping, Translation


@pytest.mark.parametrize('libass', [True, False])
def test_manual_typing_does_not_switch_to_default_position_or_flash_badge(ui, libass):
    b = ui.bridge
    b.document.project.settings['libass_preview'] = libass
    install_cues(ui)
    present(ui, 1)
    before = b.media['subtitleRows'][0].copy()
    assert b.command('row.edit', dict(id='m0', text='字幕修改'))
    snap = b.media
    assert snap['subtitleLayoutPending'] and snap['subtitleLayoutBuffered']
    assert snap['subtitleRows'] == [dict(before, text='字幕修改')]
    assert before != snap['subtitleRows'][0]
    delay(15)
    assert not find(ui, 'subtitleLayoutPendingBadge').isVisible()
    assert not find(ui, 'subtitleFallback').isVisible()
    wait_until(lambda: not b.media['subtitleLayoutPending'])
    assert b.media['subtitleRows'][0]['text'] == '字幕修改'
    assert not b.media['subtitleLayoutBuffered']


def test_do_not_paint_old_layout_across_a_gap_or_another_media(ui):
    b = ui.bridge
    install_cues(ui)
    present(ui, 1)
    assert b.command('row.edit', dict(id='m0', text='new'))
    assert b.media['subtitleLayoutBuffered']
    b.media_controller._state['positionSeconds'] = 1.1
    assert not b.media['subtitleRows'] and not b.media['subtitleText']
    b.media_controller._state['positionSeconds'] = 0.1
    b.media_controller.epoch += 1
    assert not b.media['subtitleRows'] and not b.media['previewAssText']


def test_replaced_cue_does_not_inherit_the_original_position(ui):
    b = ui.bridge
    p = install_cues(ui)
    present(ui, 1)
    p.mappings[0].id = 'replacement'
    b._changed()
    assert b.media['activeCueIds'] == ['replacement']
    assert not b.media['subtitleRows']
    wait_until(lambda: not b.media['subtitleLayoutPending'])
    assert b.media['subtitleRows'][0]['cueId'] == 'replacement'


def test_hidden_main_preview_releases_and_replays_latest_frame(ui):
    b = ui.bridge
    install_cues(ui)
    present(ui, 1)
    sink = find(ui, 'videoPreview').property('videoSink')
    for _ in range(4):
        ui.panel.setVisible(False)
        assert sink not in b.media_controller._sinks
        ui.panel.setVisible(True)
        assert b.media_controller._sinks.count(sink) == 1
        assert sink.videoFrame().isValid()
    assert len(b.media_controller._watched_sinks) == 1


@pytest.mark.parametrize('prefs, expected', [
    ({}, ' · Shift+Space'),
    ({'shortcutConflicts': {'sKey': 'aegisub', 'qwedrKeys': 'aegisub'}}, ' · R / S'),
    ({'shortcutOverrides': {'auditionLine': 'Alt+9'}}, ' · Alt+9'),
    ({'shortcutOverrides': {'auditionLine': ''}}, ''),
])
def test_hint_tracks_resolved_audition_binding(prefs, expected):
    assert resolve_shortcuts(prefs)['auditionHint'] == expected


def make_backup(app, folder, ending):
    b = Bridge(storage_dir=folder, startup=True)
    try:
        b.begin_desktop_session()
        assert not b.state['startupRecoveryAvailable']
        b.document.project.translations = [Translation('t', '需要找回的歌词')]
        b.document.project.mappings = [Mapping('m', ['t'], start=.1, end=1.)]
        b._changed()
        b._save(False)
        wait_until(lambda: not b._save_running)
        assert RecoveryNotice(folder).previous
        if ending == 'explicit':
            b._save(True, str(folder.parent/'saved.lyria'))
            wait_until(lambda: not b._save_running)
            assert b.document.revision == b.document.saved_revision
        elif ending == 'normal':
            b.end_desktop_session()
        # An interrupted session never calls end_desktop_session in app_qt.
    finally:
        b.shutdown()
        b.wait_for_shutdown(app)
    return next(folder.glob('*.recovery.lyria'))


@pytest.mark.parametrize('ending', ['normal', 'explicit', 'interrupted'])
def test_recovery_prompt_reopens_as_unsaved_and_preserves_backup(application, tmp_path, ending):
    folder = tmp_path/'profile'
    original = make_backup(application, folder, ending)
    data = original.read_bytes()
    b = Bridge(storage_dir=folder, startup=True)
    try:
        b.begin_desktop_session()
        assert b.state['startupRecoveryAvailable'] == (ending == 'interrupted')
        if ending == 'interrupted':
            assert b.command('project.recover', {'lastSession': True})
            wait_until(lambda: bool(b.document.project.mappings))
            assert b.document.project.translations[0].text == '需要找回的歌词'
            assert not b.path and b.state['project']['dirty']
            assert not b.state['startupRecoveryAvailable']
        assert original.read_bytes() == data
    finally:
        b.shutdown()
        b.wait_for_shutdown(application)


def test_changed_or_missing_backup_never_prompts(application, tmp_path):
    folder = tmp_path/'profile'
    path = make_backup(application, folder, 'interrupted')
    notice = RecoveryNotice(folder)
    path.write_bytes(path.read_bytes() + b'\n')
    with pytest.raises(ValueError):
        notice.restore_path()
    assert not RecoveryNotice(folder).previous
    path.unlink()
    assert not RecoveryNotice(folder).previous


@pytest.mark.parametrize('lines', [2, 3])
@pytest.mark.parametrize('libass', [False, True])
def test_edit_during_lead_in_keeps_all_visible_subtitles(ui, lines, libass):
    b = ui.bridge
    b.document.project.settings.update(simultaneous_lines=lines, karaoke_lead_in_seconds=1.5,
                                       libass_preview=libass)
    install_cues(ui, entries=[(0., 1., '第一句'), (1., 2., '下一句')])
    present(ui, 5)
    before = [dict(item) for item in b.media['subtitleRows']]
    assert [r['cueId'] for r in before] == ['m0', 'm1']
    assert b.media['activeCueIds'] == ['m0']
    assert b.command('timeline.manualMode', {'enabled': True})
    assert b.command('row.edit', {'id': 'm0', 'text': '改过的歌词'})
    snapshot = b.media
    assert snapshot['subtitleLayoutBuffered']
    assert snapshot['subtitleRows'] == [dict(before[0], text='改过的歌词'), before[1]]
    assert snapshot['activeCueIds'] == ['m0']
    delay(15)
    assert not find(ui, 'subtitleLayoutPendingBadge').isVisible()
    assert not find(ui, 'subtitleFallback').isVisible()
    wait_until(lambda: not b.media['subtitleLayoutPending'])
    assert [r['text'] for r in b.media['subtitleRows']] == ['改过的歌词', '下一句']
    assert b.command('settings.set', {'key': 'simultaneousLines', 'value': 1})
    assert not b.media['subtitleLayoutBuffered']


def test_top_edge_anchor_is_not_replaced_during_layout(ui):
    # With a top ROI at 12px, the "above original" baseline is exactly zero.
    ui.bridge.document.project.settings.update(
        roi=[0,12,640,72], subtitle_position='above_original', libass_preview=False)
    install_cues(ui, resolution=(640,360), entries=[(0., 1., '顶部')], layout=False)
    present(ui, 1)
    label = find(ui, 'subtitleFallback')
    assert label.isVisible()
    assert ui.bridge.uiState['settings']['subtitleFallbackStyle']['y'] == 0.
    assert label.y() + label.implicitHeight() == pytest.approx(ui.panel.property('stagePictureRect').y())
