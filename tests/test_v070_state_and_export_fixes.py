"""v0.7 first-leg regressions, graduated from review_cases.py and extra_cases.py.

All projects, inputs, backups and export destinations are generated in tmp_path;
no external assets, network clients or inference models are required.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import json
import os
import subprocess
import sys
import threading
import time

import pytest
from PySide6.QtWidgets import QApplication

from desktop_qt.capsule_pairing_dialog import CapsulePairingDialog
from desktop_qt.controller import Bridge
from lyricsync.export import export_project, resolve_cue_bilingual_parts, validate_project
from lyricsync.local_alignment import request_rows
from lyricsync.model import Lyric, Mapping, Project, Translation
from lyricsync.project_document import DocumentConflictError, ProjectDocument, load_document, write_document

from test_dev10_alignment_completion import run_result
from test_qt_entry_initialization_dev5 import ready, settled, wait
from test_v062_bilingual_and_audio_stage import originals


def bilingual(first='原一', second='原二'):
    project = Project(video={'width': 640, 'height': 360, 'duration': 4.0})
    project.lyrics = [Lyric('l1', first, .2, .9), Lyric('l2', second, 1.2, 1.9)]
    project.translations = [Translation('t1', '译一'), Translation('t2', '译二')]
    project.mappings = [
        Mapping('m1', ['t1'], ['l1'], start=.2, end=.9, confirmed=True, method='import'),
        Mapping('m2', ['t2'], ['l2'], start=1.2, end=1.9, confirmed=True, method='import'),
    ]
    project.settings['subtitle_content_mode'] = 'bilingual_source_first'
    return project


def save_project(path, project=None):
    doc = ProjectDocument(project=project if project is not None else bilingual())
    doc.mark_exported(doc.revision)
    write_document(doc.snapshot(explicit_save=True), path)
    return doc


def open_bridge(bridge, path):
    assert bridge.command('project.open', {'path': str(path)})
    settled(bridge)
    assert bridge.path == str(path), bridge.state['error']


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def make_bridge(tmp_path, app):
    @contextmanager
    def context(name):
        b = Bridge(storage_dir=tmp_path / name)
        try:
            yield b
        finally:
            b.shutdown()
            b.wait_for_shutdown(app)
    return context


def test_open_during_edit_does_not_discard_the_active_document(tmp_path, make_bridge, monkeypatch):
    import desktop_qt.controller as controller
    old = tmp_path / 'A.lyria'
    new = tmp_path / 'B.lyria'
    old_id = save_project(old).id
    save_project(new, bilingual('新一', '新二'))
    entered, release = threading.Event(), threading.Event()
    load = controller.load_document

    def delayed(path, **kwargs):
        if Path(path) == new:
            entered.set()
            assert release.wait(5)
        return load(path, **kwargs)

    with make_bridge('editor') as b:
        open_bridge(b, old)
        monkeypatch.setattr(controller, 'load_document', delayed)
        assert b.command('project.open', {'path': str(new)})
        try:
            wait(entered.is_set)
            assert b.command('row.edit', {'id': 'm1', 'text': '加载时输入'})
        finally:
            release.set()
        settled(b)
        assert '已改变' in b.state['error']
        assert b.path == str(old) and b.document.id == old_id
        assert b.document.revision > b.document.saved_revision
        assert b.document.main_timeline[0].text_override == '加载时输入'
        assert b.command('history.undo', {})
        assert b.document.main_timeline[0].text_override is None


def test_two_editors_conflict_preserves_file_backup_and_both_edits(tmp_path, make_bridge):
    path = tmp_path / 'main.lyria'
    save_project(path)
    with make_bridge('writer-a') as a, make_bridge('writer-b') as b:
        open_bridge(a, path)
        open_bridge(b, path)
        assert a.command('row.edit', {'id': 'm1', 'text': 'A独有'})
        assert a.command('project.save', {})
        settled(a)
        backup = path.with_name(path.name + '.bak')
        before = path.read_bytes(), backup.read_bytes()
        assert load_document(path).main_timeline[0].text_override == 'A独有'
        for value in ('B第一次', 'B第二次'):
            assert b.command('row.edit', {'id': 'm2', 'text': value})
            assert b.command('project.save', {})
            settled(b)
            assert '另存为' in b.state['error']
            assert (path.read_bytes(), backup.read_bytes()) == before
            assert b.document.revision > b.document.saved_revision
        dest = tmp_path / 'B-copy.lyria'
        assert b.command('project.saveAs', {'path': str(dest)})
        settled(b)
        assert load_document(dest).main_timeline[1].text_override == 'B第二次'


def test_equally_sized_external_rewrite_with_restored_mtime_is_rejected(tmp_path):
    p = tmp_path / 'same-size.lyria'
    save_project(p)
    doc = load_document(p)
    data, stat = p.read_bytes(), p.stat()
    changed = data.replace('原一'.encode(), '原甲'.encode())
    assert changed != data and len(changed) == len(data)
    p.write_bytes(changed)
    os.utime(p, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    doc.touch()
    with pytest.raises(DocumentConflictError, match='另存为'):
        write_document(doc.snapshot(explicit_save=True), p)
    assert p.read_bytes() == changed
    assert not p.with_name(p.name + '.bak').exists()


def test_competing_writers_compare_and_rotate_serially(tmp_path):
    p = tmp_path / 'racing.lyria'
    save_project(p)
    originals = p.read_bytes()
    docs = [load_document(p), load_document(p)]
    gate = threading.Barrier(2)

    def write(n):
        d = docs[n]
        d.project.settings['writer'] = n
        d.touch()
        gate.wait(timeout=5)
        try:
            write_document(d.snapshot(explicit_save=True), p)
        except DocumentConflictError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as ex:
        won = list(ex.map(write, range(2)))
    assert sum(won) == 1
    assert load_document(p).project.settings['writer'] == won.index(True)
    assert p.with_name(p.name + '.bak').read_bytes() == originals


@pytest.mark.skipif(os.name != 'nt', reason='Windows split runtimes use separate TEMP directories')
def test_two_windows_processes_with_different_temp_cannot_both_commit(tmp_path):
    target = tmp_path / 'concurrent.lyria'
    save_project(target)
    before = target.read_bytes()
    worker = """
from pathlib import Path
import sys, time
import lyricsync.project_document as storage
target, scratch, name = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
doc = storage.load_document(target)
doc.project.settings['writer'] = name
doc.touch()
original = storage.atomic_json
def hold_after_compare(path, obj, *args, **kwargs):
    if Path(path) == target and name == 'A':
        compare = kwargs['before_replace']
        def blocked():
            compare()
            (scratch/'compared-A').touch()
            end = time.monotonic() + 20
            while not (scratch/'release-A').exists() and time.monotonic() < end:
                time.sleep(.01)
            assert (scratch/'release-A').exists()
        kwargs['before_replace'] = blocked
    return original(path, obj, *args, **kwargs)
storage.atomic_json = hold_after_compare
(scratch/('attempt-' + name)).touch()
try:
    storage.write_document(doc.snapshot(explicit_save=True), target)
except storage.DocumentConflictError:
    print('CONFLICT')
else:
    print('SAVED')
"""

    def start(name):
        private = tmp_path / ('tmp-' + name)
        private.mkdir()
        env = dict(os.environ, TMP=str(private), TEMP=str(private), TMPDIR=str(private))
        return subprocess.Popen([sys.executable, '-B', '-c', worker, str(target), str(tmp_path), name],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)

    def reached(marker, proc):
        end = time.monotonic() + 12
        while not (tmp_path / marker).exists() and time.monotonic() < end and proc.poll() is None:
            time.sleep(.01)
        assert (tmp_path / marker).is_file(), (marker, proc.poll())

    with start('A') as first:
        reached('compared-A', first)
        with start('B') as second:
            try:
                reached('attempt-B', second)
                # A holds the mutex after comparison but before atomically
                # replacing. Without the shared mutex B can write the old file.
                with pytest.raises(subprocess.TimeoutExpired):
                    second.wait(timeout=.6)
            finally:
                (tmp_path / 'release-A').touch()
            first_out, first_err = first.communicate(timeout=12)
            second_out, second_err = second.communicate(timeout=12)
    assert first.returncode == second.returncode == 0, (first_err, second_err)
    assert first_out.strip() == 'SAVED' and second_out.strip() == 'CONFLICT'
    assert load_document(target).project.settings['writer'] == 'A'
    assert target.with_name(target.name + '.bak').read_bytes() == before


def test_changed_original_replaces_alignment_input_and_merged_export_keeps_its_sibling(tmp_path, make_bridge):
    path = tmp_path / 'merge.lyria'
    save_project(path)
    with make_bridge('bilingual') as b:
        open_bridge(b, path)
        lines = lambda: [x['text'] for x in request_rows(b.document, text_source='reference')]
        assert lines() == ['原一', '原二']
        assert b.command('row.editSource', {'id': 'm1', 'text': '原一改'})
        assert lines() == ['原一改', '原二']
        assert b.command('row.merge', {'id': 'm1', 'ids': ['m1', 'm2']})
        cue, = b.document.main_timeline
        assert b.command('row.confirm', {'id': cue.id, 'value': True})
        cue, = b.document.main_timeline
        p = b.document.project
        assert resolve_cue_bilingual_parts(p, cue) == ('原一改\n原二', '译一译二')
        assert not validate_project(p)
        for ext in ('ass', 'srt', 'lrc'):
            out = tmp_path / f'merged.{ext}'
            assert b.command('export.ass', {'path': str(out), 'format': ext, 'directSrt': True})
            settled(b)
            body = out.read_text('utf-8-sig')
            if ext == 'ass':
                body = '\n'.join(x for x in body.splitlines() if x.startswith('Dialogue:'))
            for text in ('原一改', '原二', '译一', '译二'):
                assert text in body
            assert body.index('原一改') < body.index('原二')


def test_source_edit_replaces_only_one_of_two_identical_occurrences_after_reopening(tmp_path, make_bridge):
    path = tmp_path / 'repeat.lyria'
    save_project(path, bilingual('同一句', '同一句'))
    with make_bridge('edit-repeat') as b:
        open_bridge(b, path)
        assert b.command('row.editSource', {'id': 'm1', 'text': '只改第一句'})
        edited_id, = b.document.main_timeline[0].lyric_ids
        assert edited_id != 'l1'
        assert b.command('project.save', {})
        settled(b)
    with make_bridge('read-repeat') as b:
        open_bridge(b, path)
        ids = {l.id: l for l in b.document.project.lyrics}
        assert ids['l1'].text == ids['l2'].text == '同一句'
        assert ids[edited_id].subtitle_metadata['cue_source_replaces'] == ['l1']
        assert [m.lyric_ids for m in b.document.main_timeline] == [[edited_id], ['l2']]
        rows = request_rows(b.document, text_source='reference')
        assert [(r['lyric_ids'], r['text']) for r in rows] == [([edited_id], '只改第一句'), (['l2'], '同一句')]


def write_srt(path, words):
    path.write_text('\n\n'.join(f'{n+1}\n00:00:0{n},100 --> 00:00:0{n},800\n{text}'
                                for n, text in enumerate(words)) + '\n', encoding='utf-8')


def test_both_accumulated_pool_sources_are_protected_even_after_reopen(tmp_path, make_bridge):
    files = [tmp_path / 'a.srt', tmp_path / 'b.srt']
    with make_bridge('pool') as b:
        ready(b, 'audio')
        assert b._adopt_project(originals(2))
        b.stage = 'review'
        b._changed()
        for i, path in enumerate(files):
            write_srt(path, ['译文' + ('甲', '乙')[i]])
            assert b.command('input.import', {'path': str(path), 'role': 'translation', 'poolOnly': True})
            settled(b)
        dlg = CapsulePairingDialog(b)
        try:
            assert dlg.apply_button.isEnabled()
            dlg.apply_button.click()
        finally:
            dlg.close()
        for row in list(b.document.main_timeline):
            assert b.command('row.confirm', {'id': row.id, 'value': True})
        assert not validate_project(b.document.project)
        saved = tmp_path / 'pool.lyria'
        assert b.command('project.saveAs', {'path': str(saved)})
        settled(b)
        restored = load_document(saved)
        for path in files:
            before = path.read_bytes()
            assert path in {Path(x) for x in b._protected_paths() if x}
            b.command('export.ass', {'format': 'srt', 'path': str(path), 'overwrite': True, 'directSrt': True})
            settled(b)
            assert path.read_bytes() == before
            with pytest.raises(ValueError, match='原导入素材'):
                export_project(restored.project, path, overwrite=True)
            assert path.read_bytes() == before


def test_old_mixed_tombstone_keeps_only_active_ranges_and_does_not_hide_malformed_records():
    from lyricsync.export import current_deletions
    retired = dict(id='old', start=0, end=4)
    live = dict(id='t1', start=0, end=1)
    deleted = dict(id='removed', translation_ids=['old', 't1'], text_segments=[retired, live])
    remaining, = current_deletions([deleted], {'t1'})
    assert remaining['translation_ids'] == ['t1'] and remaining['text_segments'] == [live]
    assert deleted['text_segments'] == [retired, live]
    # A retired segment is not evidence of full coverage of a live line.
    assert not current_deletions([dict(deleted, text_segments=[retired])], {'t1'})
    project = bilingual()
    project.settings['deleted_mappings'] = [dict(deleted, text_segments=[retired, {'id': 't1', 'start': -1, 'end': 7}])]
    assert any('已删除字幕的原始记录无效' in issue for issue in validate_project(project))


def test_replacing_main_axis_retires_its_old_deletion_records(tmp_path, make_bridge):
    a, c = tmp_path / 'first.srt', tmp_path / 'second.srt'
    write_srt(a, ['第一轮甲', '第一轮乙'])
    write_srt(c, ['第二轮丙', '第二轮丁'])
    with make_bridge('reimport') as b:
        assert b.command('project.newEntry', {'mode': 'edit'})
        assert b.command('input.import', {'role': 'translation', 'path': str(a)})
        settled(b)
        assert b.command('row.delete', {'id': b.document.main_timeline[0].id})
        deleted = b.document.project.settings['deleted_mappings']
        assert b.command('input.import', {'role': 'translation', 'path': str(c)})
        settled(b)
        assert not b.document.project.settings.get('deleted_mappings')
        for row in list(b.document.main_timeline):
            assert b.command('row.confirm', {'id': row.id, 'value': True})
        saved = tmp_path / 'updated.lyria'
        assert b.command('project.saveAs', {'path': str(saved)})
        settled(b)
        p = load_document(saved).project
        assert len(p.main_timeline) == 2
        # Simulate an older file which still contains a retired tombstone.
        p.settings['deleted_mappings'] = deleted
        for draft in (False, True):
            assert not validate_project(p, draft=draft)
            out = tmp_path / f'updated-{draft}.srt'
            assert b.command('export.ass', {'format': 'srt', 'path': str(out), 'draft': draft, 'directSrt': True})
            settled(b)
            assert '第二轮丙' in out.read_text('utf-8-sig')


def test_restoring_a_damaged_recovery_uses_valid_backup(tmp_path, make_bridge):
    p = tmp_path / 'broken.recovery.lyria'
    doc = save_project(p)
    doc.touch()
    write_document(doc.snapshot(explicit_save=True), p)
    backup = p.with_name(p.name + '.bak')
    assert backup.is_file()
    p.write_bytes(b'')
    for name, path in [('auto', p), ('manual', backup)]:
        with make_bridge(name) as b:
            assert b.command('project.restore', {'path': str(path)})
            settled(b)
            assert b.document.id == doc.id and b.document.saved_revision == -1
            assert b.path == ''
            assert [m.id for m in b.document.main_timeline] == ['m1', 'm2']
            # The UI intentionally has no normal save path after recovery, but
            # a new explicit copy must not reuse the original recovery's ID.
            fresh = tmp_path / f'restored-{name}.lyria'
            assert b.command('project.saveAs', {'path': str(fresh)})
            settled(b)
            assert load_document(fresh).id == b.document.id != doc.id


def test_save_as_isolates_both_recoveries(tmp_path, make_bridge):
    first, second = tmp_path / 'A.lyria', tmp_path / 'B.lyria'
    save_project(first, originals(2))
    with make_bridge('shared-storage') as copy, make_bridge('shared-storage') as original:
        open_bridge(copy, first)
        assert copy.command('project.saveAs', {'path': str(second)})
        settled(copy)
        open_bridge(original, first)
        a, b = original.document.id, copy.document.id
        assert a != b
        assert load_document(first).id == a and load_document(second).id == b

        def recover_edit(bridge, value):
            assert bridge.command('row.edit', {'id': 'm0', 'text': value})
            bridge.autosave_timer.stop()
            bridge._save(False)
            settled(bridge)

        recover_edit(copy, '副本B未保存')
        recover_edit(original, '原件A第一次')
        recover_edit(original, '原件A第二次')
        storage = copy.storage_dir
        read = lambda path: load_document(path).main_timeline[0].text_override
        assert read(storage / (b + '.recovery.lyria')) == '副本B未保存'
        assert read(storage / (a + '.recovery.lyria')) == '原件A第二次'
        assert read(storage / (a + '.recovery.lyria.bak')) == '原件A第一次'


def test_undo_after_manual_seed_edit_does_not_reenable_first_run(tmp_path, make_bridge):
    with make_bridge('manual-seed') as b:
        ready(b, 'audio')
        text = tmp_path / 'seed.txt'
        text.write_text('月の歌\n星の歌\n', encoding='utf-8')
        assert b.command('input.import', {'role': 'source', 'path': str(text)})
        settled(b)
        row = b.document.main_timeline[0]
        before = b.document.project.to_dict()
        assert b.command('row.edit', {'id': row.id, 'text': 'edited'})
        assert b.command('history.undo', {})
        assert b.document.project.to_dict() == before
        assert b.document.snapshot()['project'] == before
        assert b.document.timeline_initialized_once is True
        assert b._entry_capture_job('vocal') is None
        assert all(m.start is None and m.end is None for m in b.document.main_timeline)
        p = tmp_path / 'used.lyria'
        assert b.command('project.saveAs', {'path': str(p)})
        settled(b)
    assert json.loads(p.read_text(encoding='utf-8-sig'))['project']['settings']['timeline_initialized_once'] is True
    with make_bridge('reopened') as b:
        open_bridge(b, p)
        assert b.document.project.to_dict() == before
        assert b._entry_capture_job('vocal') is None


def test_untouched_seed_import_and_style_undo_do_not_persist_use(tmp_path, make_bridge):
    from lyricsync.styles import set_style_overrides
    with make_bridge('seed-style') as b:
        ready(b, 'audio')
        before = b.document.project.to_dict()
        text = tmp_path / 'seed-style.txt'
        text.write_text('月の歌\n星の歌\n', encoding='utf-8')
        assert b.command('input.import', {'role': 'source', 'path': str(text)})
        settled(b)
        seed = b.document.project.to_dict()
        row = b.document.main_timeline[0]
        set_style_overrides(b.document.project, b.history, [row.id], {'color': '#112233'})
        b._changed()
        assert b.command('history.undo', {})
        assert b.document.project.to_dict() == seed
        assert b.command('history.undo', {})
        assert b.document.project.to_dict() == before
        assert 'timeline_initialized_once' not in b.document.snapshot()['project']['settings']
        assert b.document.timeline_initialized_once is False
        assert b._entry_capture_job('vocal') is not None


def test_legacy_deleted_main_reopens_without_mutating_its_body_or_rearming(tmp_path, make_bridge):
    path = tmp_path / 'legacy-empty.lyria'
    project = Project()
    project.settings['deleted_mappings'] = [{'id': 'old', 'translation_ids': [], 'text_role': 'source_import'}]
    save_project(path, project)
    disk = load_document(path).project.to_dict()
    before = path.read_bytes()
    assert 'timeline_initialized_once' not in disk['settings']

    with make_bridge('legacy-cleared') as b:
        open_bridge(b, path)
        assert b.document.project.to_dict() == disk
        assert not b.document.main_timeline and b._entry_capture_job('vocal') is None
        assert b.document.snapshot()['project'] == disk
        assert b.document.timeline_initialized_once is True
        assert path.read_bytes() == before
        copied = tmp_path / 'legacy-copied.lyria'
        assert b.command('project.saveAs', {'path': str(copied)})
        settled(b)
        assert json.loads(copied.read_text(encoding='utf-8-sig'))['project']['settings']['timeline_initialized_once'] is True
        assert load_document(copied).timeline_initialized_once
        assert path.read_bytes() == before
    with make_bridge('new-project') as b:
        ready(b, 'audio')
        assert b._entry_capture_job('vocal') is not None


def test_deleting_all_auto_timed_rows_keeps_future_results_candidate_only(tmp_path, make_bridge, monkeypatch):
    from desktop_qt.candidate_workspace import CandidateWorkspace
    monkeypatch.setattr(CandidateWorkspace, '_offer_vocal_application', lambda *a: None)
    with make_bridge('clear') as b:
        ready(b, 'audio')
        text = tmp_path / 'song.txt'
        text.write_text('月の歌\n星の歌\n', encoding='utf-8')
        assert b.command('input.import', {'role': 'source', 'path': str(text)})
        settled(b)
        run_result(b)
        settled(b)
        assert len(b.document.main_timeline) == 2
        for row in list(b.document.main_timeline):
            assert b.command('row.delete', {'id': row.id})
        assert not b.document.main_timeline
        assert b.document.timeline_initialized_once is True
        assert 'timeline_initialized_once' not in b.document.snapshot()['project']['settings']
        run_result(b)
        settled(b)
        assert not b.document.main_timeline
        assert b.document.source_candidates and b._candidate_task['resultStatus'] == 'retained'
        p = tmp_path / 'cleared.lyria'
        assert b.command('project.saveAs', {'path': str(p)})
        settled(b)
        assert json.loads(p.read_text(encoding='utf-8-sig'))['project']['settings']['timeline_initialized_once'] is True
        assert load_document(p).timeline_initialized_once is True


def test_retained_ocr_review_popup_closes_with_its_bridge(tmp_path, make_bridge, monkeypatch, app):
    from desktop_qt.candidate_dialog import CandidateDialog
    from test_dev10_ocr_seed_regroup import run, setup

    with make_bridge('ocr-popup-close') as b:
        setup(b, tmp_path)
        path = tmp_path / 'retained-seed.lyria'
        write_document(b.document.snapshot(explicit_save=True), path)
        b.document = load_document(path)
        b._entry_reset(new=False)
        b._entry_select_mode('ocr')
        run(b, monkeypatch)
        dialog = b._ocr_result_window
        assert isinstance(dialog, CandidateDialog)
        try:
            assert dialog.isVisible()
            before = b.document.project.to_dict()
            candidate_ids = [item['id'] for item in b.document.source_candidates]
            assert candidate_ids
            b.shutdown()
            b.wait_for_shutdown(app)
            assert not dialog.isVisible(), 'Shutdown must close its retained OCR review popup.'
            assert b._ocr_result_window is None
            assert app.activeModalWidget() is not dialog
            assert b.document.project.to_dict() == before
            assert [item['id'] for item in b.document.source_candidates] == candidate_ids
        finally:
            if dialog.isVisible():
                dialog.close()

