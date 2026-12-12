"""Desktop command and rendered output contracts for the revised v0.7.3 build."""
from pathlib import Path

import pytest

from desktop_qt.controller import Bridge
from lyricsync import export
from lyricsync.frames import FrameIndex
from lyricsync.model import Mapping, Project, Translation
from tests.test_qt_preview_visibility import application
from tests.test_v022_token_editing import tok
from tools.qt_event_loop_wait import wait_until


@pytest.fixture
def desktop(application, tmp_path):
    bridge = Bridge(storage_dir=tmp_path / 'storage')
    try:
        yield bridge
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(application)


def syllables(text, start):
    return [dict(index=i, text=char, start=start+i, end=start+i+1,
                 source_start=i, source_end=i+1, origin='manual', kind='lyric',
                 ruby='', morae=[]) for i, char in enumerate(text)]


def review(bridge, project):
    bridge._adopt_project(project)
    bridge.media_controller.index = FrameIndex([i / 100 for i in range(1000)], 10.)
    bridge.stage = 'review'
    bridge.selected = project.mappings[0].id
    bridge._refresh()


@pytest.mark.parametrize('operation', ['row.split', 'timeline.razor'])
def test_folded_cut_keeps_each_timing_once_and_requires_review(desktop, operation):
    b = desktop
    row = Mapping('main', [], start=2., end=4., text_role='source_import',
                  text_override='甲乙', karaoke_units=syllables('甲乙', 2.),
                  alignment_tokens=[tok(2.1, 2.7), tok(3.1, 3.7, 1)])
    project = Project(mappings=[row])
    project.settings.update(frame_markers=[301], karaoke_export_mode='inline_kf')
    review(b, project)
    assert b.command('ass.applyGlow', {'ids': ['main']})
    assert b.command('row.confirm', {'id': 'main', 'value': True})
    assert b.command(operation, {'id': 'main', 'frame': 301, 'offsetUtf16': 1})
    edited = b.document.validate_project(b.document.project)
    main = [m for m in edited.mappings if not m.id.startswith('glow-')]
    assert [[u['text'] for u in m.karaoke_units] for m in main] == [['甲'], ['乙']]
    assert [[t['start'] for t in m.alignment_tokens] for m in main] == [[2.1], [3.1]]
    assert not any(m.confirmed for m in edited.mappings)
    assert not any(m.karaoke_units for m in edited.mappings if m.id.startswith('glow-'))
    if operation == 'row.split':
        output = export.render_project_ass(edited)
        assert r'{\kf100}甲' in output and r'{\kf100}乙' in output
        assert main[1].karaoke_units[0]['source_start'] == 0
    assert b.command('history.undo', {})
    original = next(m for m in b.document.project.mappings if m.id == 'main')
    assert original.confirmed and original.karaoke_units == syllables('甲乙', 2.)


@pytest.mark.parametrize('clear', [True, False])
def test_gradient_only_changes_color_channels_in_mixed_transforms(desktop, clear):
    p = Project(mappings=[Mapping('main', [], text_override='光', start=1., end=3.)])
    prefix = (r'{\fad(20,30)\1c&HFAFCAC&\t(10,400,1.5,\frz45\1c&H112233&\clip(1,2,3,4))'
              r'\t(300,700,\fscx120)\t(400,600,\c&H123456&)}')
    p.settings['cue_ass_effects'] = {'main': {'prefix_tags': prefix}}
    review(desktop, p)
    assert desktop.command('ass.applyGradient', {'ids': ['main'], 'clear': clear, 'mode': 'time'})
    tags = desktop.document.project.settings['cue_ass_effects']['main']['prefix_tags']
    assert r'\t(10,400,1.5,\frz45\clip(1,2,3,4))' in tags
    assert r'\t(300,700,\fscx120)' in tags and r'\fad(20,30)' in tags
    assert '112233' not in tags and '123456' not in tags
    assert tags.count(r'\t(') == (2 if clear else 3)
    assert desktop.command('history.undo', {})
    assert desktop.document.project.settings['cue_ass_effects']['main']['prefix_tags'] == prefix


def update_gate(bridge, tmp_path, launched):
    from desktop_qt.software_update_dialog import UpdateController
    from lyricsync.software_update import UpdateStatus

    # Record the handoff without executing an updater or contacting a release service.
    service = UpdateController(bridge, updater_locator=lambda: Path(__file__),
                               launcher=launched.append)
    service.status = UpdateStatus(state='available', manifest_url='manifest.json',
                                  app_zip_url='app.zip', tag='v0.7.4')
    return service


def test_update_discard_does_not_authorize_edits_during_pending_save(desktop, tmp_path, monkeypatch):
    import threading
    import desktop_qt.controller as controller

    b = desktop
    review(b, Project(mappings=[Mapping('a', [], text_override='初稿', start=0., end=2.)]))
    launched, prompts = [], []
    b.closeDialogRequested.connect(prompts.append)
    service = update_gate(b, tmp_path, launched)
    begin, release = threading.Event(), threading.Event()
    write = controller.write_document

    def delayed(snapshot, path, **kw):
        begin.set()
        assert release.wait(10)
        return write(snapshot, path, **kw)

    monkeypatch.setattr(controller, 'write_document', delayed)
    try:
        assert b.command('row.edit', {'id': 'a', 'text': '已选保存'})
        assert b.command('project.save', {'path': str(tmp_path / 'cut.lyria')})
        assert begin.wait(4)
        assert not service.apply_in_place_update(install_root=tmp_path, exit_after_launch=False)
        assert len(prompts) == 1
        assert b.command('close.resolve', {'choice': 'discard'})
        assert not launched
        assert b.command('row.edit', {'id': 'a', 'text': '等待时新写的歌词'})
    finally:
        release.set()
    wait_until(lambda: launched or len(prompts) == 2)
    assert not launched
    assert b.state['project']['dirty']
    assert b.command('close.resolve', {'choice': 'cancel'})
    assert b.document.project.mappings[0].text_override == '等待时新写的歌词'
    assert not launched


def test_second_interruption_after_restore_keeps_last_recovery(application, tmp_path):
    from tests.test_v073_manual_preview import make_backup
    storage = tmp_path / 'restore'
    backup = make_backup(application, storage, 'interrupted')
    original = backup.read_bytes()
    for attempt in range(2):
        b = Bridge(storage_dir=storage, startup=True)
        try:
            b.begin_desktop_session()
            assert b.state['startupRecoveryAvailable'], attempt
            assert b.command('project.recover', {'lastSession': True})
            wait_until(lambda: bool(b.document.project.mappings))
            assert not b.state['startupRecoveryAvailable']
            assert b.state['project']['dirty']
            if attempt:
                assert b.command('project.save', {'path': str(tmp_path / 'recovered.lyria')})
                wait_until(lambda: not b.state['project']['dirty'])
        finally:
            # No normal desktop-session termination hook during an interruption.
            b.shutdown()
            b.wait_for_shutdown(application)
    from desktop_qt.session_recovery import RecoveryNotice
    assert RecoveryNotice(storage).previous is None
    assert backup.read_bytes() == original


def test_update_with_only_autosave_active_hands_off_once(desktop, tmp_path, monkeypatch):
    import threading
    import desktop_qt.controller as controller
    b = desktop
    review(b, Project(mappings=[Mapping('a', [], text_override='初稿', start=0., end=1.)]))
    launched = []
    service = update_gate(b, tmp_path, launched)
    began, release = threading.Event(), threading.Event()
    write = controller.write_document

    def delayed(snapshot, path, **kw):
        began.set()
        assert release.wait(10)
        return write(snapshot, path, **kw)

    monkeypatch.setattr(controller, 'write_document', delayed)
    try:
        assert b.command('row.edit', {'id': 'a', 'text': '等待自动备份'})
        wait_until(began.is_set)
        assert not service.apply_in_place_update(install_root=tmp_path, exit_after_launch=False)
        assert b.command('close.resolve', {'choice': 'discard'})
        assert len(launched) == 1
    finally:
        release.set()
    wait_until(lambda: not b._save_running)
    assert len(launched) == 1


@pytest.mark.parametrize('deleted', [False, True])
def test_manual_out_point_stays_with_the_original_untimed_line(desktop, deleted):
    b = desktop
    review(b, Project(mappings=[Mapping('a', [], text_override='待打轴'),
                                Mapping('b', [], text_override='已有', start=2., end=4.),
                                Mapping('c', [], text_override='下一句')]))
    m = b.media_controller
    m._state.update(ready=True, loaded=True, playing=True, displayedFrame=101,
                    requestedFrame=101, positionSeconds=1.)
    assert b.command('timeline.manualMode', {'enabled': True})
    assert b.command('row.select', {'id': 'a'})
    assert b.command('timeline.manualMark', {})
    if deleted:
        assert b.command('row.delete', {'id': 'a'})
    m._state.update(playing=True, displayedFrame=220, requestedFrame=220, positionSeconds=2.19)
    m.presented.emit(220, 2.19)
    assert b.command('timeline.manualMark', {}) == (not deleted)
    saved = {r.id: (r.start, r.end) for r in b.document.project.mappings}
    expected = {'b': (2., 4.), 'c': (None, None)}
    if not deleted:
        expected['a'] = (1., 2.2)
        assert b.selected == 'c'
    assert saved == expected
    assert not b.state['manualTiming']['startFrame']


@pytest.mark.parametrize('offset', [1., 2.])
def test_merge_pair_slots_preserves_each_source_track(offset):
    from lyricsync import capsule_pairing as pairing
    p = Project(mappings=[
        Mapping('a', [], start=0., end=2., text_override='甲乙', text_role='source_import',
                karaoke_units=syllables('甲乙', 0.), alignment_tokens=[tok(.1, .8)]),
        Mapping('b', [], start=offset, end=offset+2., text_override='丙丁', text_role='source_import',
                karaoke_units=syllables('丙丁', offset), alignment_tokens=[tok(offset+.1, offset+.8)])],
        translations=[Translation('z', '合译')])
    draft = pairing.operate(p, 'auto_prepair')
    ids = [g['id'] for g in pairing.state(draft)['groups']]
    merged = pairing.merge_source_groups(draft, ids[::-1])
    line, = merged.mappings
    assert pairing.sources(merged)[0]['text'] == '甲乙\n丙丁'
    assert line.text_override == '合译'
    assert [u['index'] for u in line.karaoke_units] == [0, 1, 2, 3]
    assert [u['source_start'] for u in line.karaoke_units] == [0, 1, 3, 4]
    assert [t['start'] for t in line.alignment_tokens] == [.1, offset+.1]
    assert (line.start, line.end) == (0., offset+2.)
    assert all(u['end'] <= v['start'] for u,v in zip(line.karaoke_units, line.karaoke_units[1:]))
    assert len(draft.mappings) == 2
    Project.from_dict(merged.to_dict()).validate_timeline()


@pytest.mark.parametrize('role', ['source', 'translation'])
@pytest.mark.parametrize('at, end', [('03.00', 7.), ('09.98', 10.), ('11.00', None)])
def test_lrc_shared_tail_with_media_does_not_change_evidence(desktop, tmp_path, role, at, end):
    import wave
    clip = tmp_path / 'ten.wav'
    with wave.open(str(clip), 'wb') as out:
        out.setparams((1, 2, 8000, 0, 'NONE', ''))
        out.writeframes(bytes(160000))
    b = desktop
    assert b.command('project.newEntry', {'mode': 'audio' if role == 'source' else 'edit'})
    p = b.document.project
    p.inputs['audio'] = str(clip)
    p.video = dict(duration=10., width=640, height=360)
    b.media_controller.index = FrameIndex([i / 100 for i in range(1000)], 10.)
    b._changed()
    path = tmp_path / 'duet.LRC'
    path.write_text(f'[00:01.00]首句\n[00:{at}]同唱甲\n[00:{at}]同唱乙\n', encoding='utf-8')
    assert b.command('input.import', {'role': role, 'path': str(path)})
    wait_until(lambda: not b.state['task']['running'])
    assert not b.state['error']
    p = b.document.project
    assert len(p.mappings) == 3
    assert [(r.start, r.end) for r in p.mappings[1:]] == [(float(at), end)] * 2
    evidence = p.lyrics if role == 'source' else p.translations
    assert all(r.end is None for r in evidence[1:])
    if end is None:
        assert '3 句时间超出当前媒体总时长' in b.state['status']
    else:
        assert '补齐' in b.state['status']
    assert b.command('history.undo', {})
    assert not b.document.project.mappings


@pytest.mark.parametrize('operation', ['row.split', 'timeline.razor'])
def test_folded_cut_does_not_erase_an_independent_coincident_track(desktop, operation):
    b = desktop
    independent = Mapping('voice', [], start=2., end=4., text_role='source_import',
                          text_override='合唱', karaoke_units=syllables('合唱', 2.),
                          alignment_tokens=[tok(2.2, 2.6), tok(3.2, 3.6, 1)])
    other = Mapping('main', [], start=2., end=4., text_role='source_import', text_override='合唱')
    project = Project(mappings=[independent, other])
    project.settings.update(frame_markers=[301])
    review(b, project)
    assert b.command('ass.applyGlow', {'ids':['main']})
    assert b.command('view.collapseFxLayers', {'collapsed': True})
    assert b.command(operation, {'id': 'main', 'frame': 301, 'offsetUtf16': 1})
    rows = b.document.validate_project(b.document.project).mappings
    assert len(rows) == 6
    assert [u['text'] for row in rows for u in row.karaoke_units] == ['合', '唱']
    assert [u['start'] for row in rows for u in row.alignment_tokens] == [2.2, 3.2]
    assert b.command('history.undo', {})
    assert b.document.project.mappings[0].karaoke_units == syllables('合唱', 2.)
