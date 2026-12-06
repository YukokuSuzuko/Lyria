"""v0.6.3 bilingual release acceptance through the desktop, subtitle and audio paths."""
from copy import deepcopy
from dataclasses import asdict
import re
import wave

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QFileDialog

from desktop_qt.capsule_pairing_dialog import CapsulePairingDialog
from lyricsync import ass_fx_presets as fx
from lyricsync.capsule_pairing import auto_prepair, operate, sources, state
from lyricsync.export import export_project, render_project_ass, validate_project, resolve_cue_bilingual_parts
from lyricsync.libass_renderer import LibassRenderer
from lyricsync.model import Lyric, Mapping, Project, Translation
from lyricsync.project_document import load_document
from test_qt_entry_initialization_dev5 import bridge, settled
from test_qt_review_selection import application, find, settle, ui
from tools.qt_event_loop_wait import wait_until


def originals(count=8):
    p = Project(video={'width': 640, 'height': 360, 'duration': 12.})
    p.settings.update(font_size=36, subtitle_position='bottom')
    for i in range(count):
        text = '同じ夜' if i in (0, 1) else f'月のうた{i}'
        p.lyrics.append(Lyric(f'l{i}', text, float(i), i+.9))
        p.mappings.append(Mapping(f'm{i}', [], [f'l{i}'], start=float(i), end=i+.9,
                                  text_role='source_import', text_override=text))
    return p


def paired(count=8):
    p = originals(count)
    p.translations = [Translation(f't{i}', '同一句' if i < 2 else f'月下歌声{i}') for i in range(count)]
    return auto_prepair(p)


def test_interactive_import_draft_apply_undo_save_and_export(bridge, tmp_path, monkeypatch):
    p = originals()
    assert bridge._adopt_project(p)
    bridge.stage = 'review'
    bridge._entry_mode = bridge.document.entry_mode = 'audio'
    bridge._changed()
    words = ['同一句', '同一句'] + [f'月下歌声{i}' for i in range(2, 8)]
    path = tmp_path/'translation.txt'
    path.write_text('\n'.join(words), encoding='utf-8')
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a, **k: (str(path), ''))
    seen = []
    real_exec = QDialog.exec

    def inspect_and_close(dialog):
        seen.append((dialog.middle.count(), dialog.left.count(), dialog.right.count(),
                     dialog.apply_button.isEnabled(), deepcopy(bridge.document.main_timeline)))
        QTimer.singleShot(0, dialog.reject)
        return real_exec(dialog)

    monkeypatch.setattr(CapsulePairingDialog, 'exec', inspect_and_close)
    assert bridge.command('input.import', {'role': 'translation', 'poolOnly': True})
    wait_until(lambda: bool(seen), timeout_ms=10000)
    assert seen == [(8, 0, 0, True, p.mappings)]
    assert bridge.document.main_timeline == p.mappings
    before = bridge.document.project.to_dict()
    depth = len(bridge.history.undo_stack)
    dlg = CapsulePairingDialog(bridge)
    dlg.apply_button.click()
    assert dlg.result() == QDialog.Accepted, dlg.status.text()
    assert len(bridge.history.undo_stack) == depth+1
    saved = bridge.document.project
    assert validate_project(saved, draft=True) == []
    imported = [t.id for t in saved.translations if not t.subtitle_metadata.get('capsule_derived')]
    assert len(set(imported)) == 8
    assert [g['piece_ids'] for g in state(saved)['groups']] == [[key] for key in imported]
    assert bridge.command('history.undo', {})
    assert bridge.document.project.to_dict() == before
    assert bridge.command('history.redo', {})
    for row in bridge.document.main_timeline:
        assert bridge.command('row.confirm', {'id': row.id, 'value': True})
    assert validate_project(bridge.document.project) == []
    project_path = tmp_path/'song.lyria'
    assert bridge.command('project.saveAs', {'path': str(project_path)})
    settled(bridge)
    reopened = load_document(project_path).project
    assert validate_project(reopened) == []
    assert reopened.settings['subtitle_content_mode'] == 'bilingual_source_first'
    for mode in ('bilingual_source_first', 'bilingual_trans_first', 'source_only', 'main'):
        assert bridge.command('view.subtitleContentMode', {'mode': mode})
        expect = {'bilingual_source_first': ['月のうた2', '月下歌声2'], 'bilingual_trans_first': ['月下歌声2', '月のうた2'],
                  'source_only': ['月のうた2'], 'main': ['月下歌声2']}[mode]
        for ext in ('ass', 'srt', 'lrc'):
            target = tmp_path/f'{mode}.{ext}'
            assert bridge.command('export.ass', {'path': str(target), 'format': ext, 'directSrt': True})
            settled(bridge)
            assert target.exists(), bridge.state['error']
            body = target.read_text('utf-8-sig')
            if ext == 'ass':
                lines = [r for r in body.splitlines() if r.startswith('Dialogue:')]
                assert len(lines) == 8
                visible = re.sub(r'\{[^}]*\}', '', lines[2].split(',', 9)[-1]).split(r'\N')
                assert visible == expect
            elif ext == 'srt':
                assert body.strip().split('\n\n')[2].splitlines()[2:] == expect
            else:
                lines = body.splitlines()
                assert len(lines) == 8 and lines[2] == '[00:02.00]'+' / '.join(expect)
                assert all(len(re.findall(r'\[\d+:\d+\.\d+\]', line)) == 1 for line in lines)
    dlg.deleteLater()


def test_shift_double_click_and_local_history(bridge):
    project = originals(3)
    project.translations = [Translation(f't{i}', f'译文{i}') for i in range(3)]
    assert bridge._adopt_project(project)
    dlg = CapsulePairingDialog(bridge)
    dlg.show()
    try:
        original = dlg._draft.to_dict()
        gid = state(dlg._draft)['groups'][0]['id']
        assert dlg.change('shift_down', target=gid)
        assert [g['piece_ids'] for g in state(dlg._draft)['groups']] == [[], ['t0'], ['t1']]
        assert dlg.right.count() == 1
        assert dlg.change('shift_up', target=gid)
        assert [g['piece_ids'] for g in state(dlg._draft)['groups']] == [['t0'], ['t1'], ['t2']]
        dlg.history(False)
        dlg.history(False)
        assert dlg._draft.to_dict() == original
        dlg.clear_groups()
        assert dlg.left.count() == dlg.right.count() == 3
        dlg.add_all()
        dlg.middle.setCurrentRow(1)
        point = dlg.right.visualItemRect(dlg.right.item(2)).center()
        QTest.mouseClick(dlg.right.viewport(), Qt.LeftButton, Qt.NoModifier, point)
        QTest.mouseDClick(dlg.right.viewport(), Qt.LeftButton, Qt.NoModifier, point)
        assert state(dlg._draft)['groups'][1]['piece_ids'] == ['t2']
        assert bridge.document.project.to_dict() == project.to_dict()
    finally:
        dlg.reject()
        dlg.deleteLater()


def test_partial_or_unbound_same_text_blocks_export_and_tombstones_count(tmp_path):
    p = originals(2)
    p.translations = [Translation('A', '同文字'), Translation('B', '同文字')]
    p = operate(p, 'split', ids=['A'], offset=1)
    p = auto_prepair(p)
    assert validate_project(p, draft=True) == ['仍有 1 句导入译文未排入时间轴']
    from lyricsync.hardsub_burn import burn_hardsub_video
    video = tmp_path/'source.mp4'
    video.touch()
    for draft in (True, False):
        with pytest.raises(ValueError, match='1 句导入译文未排入时间轴'):
            burn_hardsub_video(p, video_path=video, output_path=tmp_path/'out.mp4', include_draft=draft)
    first, second = state(p)['groups']
    p = operate(p, 'remove', ids=[second['id']])
    assert validate_project(p, draft=True) == ['仍有 2 句导入译文未排入时间轴']
    assert len([t for t in p.translations if t.subtitle_metadata.get('capsule_derived')]) == 1
    pieces = state(p)['pieces']
    p = operate(p, 'bind', ids=[pieces[1]['id'], 'B'], target=first['id'])
    assert validate_project(p, draft=True) == []
    p.settings['deleted_mappings'] = [asdict(p.mappings.pop(0))]
    p.translations.append(Translation('unused', '旧缓存', subtitle_metadata={'capsule_derived':True, 'origin_ids':['A']}))
    assert validate_project(p, draft=True) == []
    p = operate(p, 'remove', ids=[first['id']])
    assert 'unused' not in {t.id for t in p.translations}
    assert set(p.settings['deleted_mappings'][0]['translation_ids']) <= {t.id for t in p.translations}


def test_ocr_slice_provenance_counts_exact_character_ranges():
    p = Project(translations=[Translation('root','甲乙丙'), Translation('same','甲乙丙')])
    for ident, a, b in [('a',0,1),('bc',1,3)]:
        p.translations.append(Translation(ident, '甲乙丙'[a:b], subtitle_metadata={
            'capsule_derived':True,'origin_translation_id':'root','char_start':a,'char_end':b}))
    p.mappings = [Mapping('r',['a'],start=0.,end=1.,confirmed=True), Mapping('s',['same'],start=1.,end=2.,confirmed=True)]
    assert any('未分配' in msg for msg in validate_project(p))
    p.settings['deleted_mappings'] = [asdict(Mapping('old',['bc'], start=2.,end=3.))]
    assert validate_project(p) == []


@pytest.mark.parametrize('mode,source_above',[('bilingual_source_first',True),('bilingual_trans_first',False)])
def test_native_libass_pixels_reset_gradient_and_mirror_glow(mode, source_above, tmp_path):
    p = paired(1)
    row = p.mappings[0]
    row.text_override = fx.build_char_gradient_text('朝霞晚霞','#FF1515','#1515FF')
    row.confirmed = True
    gid = fx.apply_glow_layers(p, target_ids=['m0'], glow_color='#10FF10',blur=3,bord=0)['created_glow_ids'][0]
    out = tmp_path/'colored.ass'
    export_project(p, out, content_mode=mode)
    script = out.read_text('utf-8-sig')
    assert len([l for l in script.splitlines() if l.startswith('Dialogue:') and r'\N{\r' in l and r'\fs28' in l]) == 2
    with LibassRenderer(640,360) as renderer:
        renderer.set_script(render_project_ass(p,content_mode=mode,omitted_ids=[gid]))
        r,g,b,a = np.moveaxis(renderer.render(450).rgba.astype('int16'), -1, 0)
        white = (r>190)&(g>190)&(b>190)&(a>180)
        red = (r>g+80)&(r>b+80)&(a>160)
        blue = (b>g+80)&(b>r+80)&(a>160)
        wy = white.nonzero()[0]
        cy = (red|blue).nonzero()[0]
        assert min(white.sum(),red.sum(),blue.sum()) > 12
        assert wy.max()<cy.min() if source_above else cy.max()<wy.min()
        renderer.set_script(render_project_ass(p,content_mode=mode,omitted_ids=['m0']))
        r,g,b,a = np.moveaxis(renderer.render(450).rgba.astype('int16'),-1,0)
        green = (g>r+30)&(g>b+30)&(a>30)
        assert green[round(wy.mean())].sum() > 4
        assert green[round(cy.mean())].sum() > 4


def test_legacy_asr_and_shared_lyric_source_edit(bridge):
    p = originals(2)
    p.mappings[0].lyric_ids = []
    p.mappings[0].text_role = 'source_asr'
    p.mappings[0].text_override = '歌い出し'
    p.translations = [Translation('t0','开头'),Translation('t1','同夜')]
    p = auto_prepair(p)
    assert resolve_cue_bilingual_parts(p,p.mappings[0]) == ('歌い出し','开头')
    shared = deepcopy(p.mappings[1])
    shared.id = 'repeat'
    p.mappings.append(shared)
    assert bridge._adopt_project(p)
    bridge._changed()
    before = bridge.document.project.to_dict()
    for ident in ('m0','m1'):
        for word in ('変更一','変更二'):
            assert bridge.command('row.editSource',{'id':ident,'text':word}), bridge.state['error']
            live = bridge.document.project
            assert next(s for s in sources(live) if s['id']==ident)['text'] == word
            assert next(s for s in sources(live) if s['id']=='repeat')['text'] == '同じ夜'
        assert bridge.command('history.undo',{})
        assert bridge.command('history.undo',{})
        assert bridge.document.project.to_dict() == before


def click_at(window,item,double=False):
    assert item is not None and item.isVisible()
    point = item.mapToScene(QPointF(item.width()/2,item.height()/2)).toPoint()
    if double:
        QTest.mouseDClick(window,Qt.LeftButton,Qt.NoModifier,point)
    else:
        QTest.mouseClick(window,Qt.LeftButton,Qt.NoModifier,point)


def test_review_editors_and_single_timeline_block(ui):
    b, w = ui.bridge, ui.window
    assert b._adopt_project(paired(2))
    b._entry_mode='edit'
    b.selected='m0'
    b._ensure_virtual_timeline(5.)
    b._changed()
    w.resize(1500,950)
    settle(ui.app,lambda: bool(find(w,'timelineText_m0')))
    def caption():
        return find(w,'timelineText_m0').property('text')
    assert caption()=='同じ夜 · 同一句'
    for mode, expected in [('source','同じ夜'),('translation','同一句'),('bilingual','同じ夜 · 同一句')]:
        click_at(w,find(w,'timelineTextMode_'+mode))
        settle(ui.app,lambda:caption()==expected)
    from PySide6.QtWidgets import QApplication, QInputDialog
    def submit_timeline_source():
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, QInputDialog):
            dialog.setTextValue('時間軸原文')
            dialog.accept()
    # This is the clip's actual double-click action and nested edit dialog.
    QTimer.singleShot(120, submit_timeline_source)
    click_at(w,find(w,'timelineText_m0'),double=True)
    settle(ui.app,lambda:sources(b.document.project)[0]['text']=='時間軸原文')
    assert b.command('history.undo',{})
    for full,label,editor in [(False,'rowSource_m0','rowSourceEditor_m0'),(True,'fullSource_m0','fullSourceEditor_m0')]:
        if full:
            click_at(w,find(w,'reviewToggleFullWidthBtn'))
            settle(ui.app,lambda:bool(w.property('fullWidthReview')))
        cell=find(w,label)
        click_at(w,cell,double=True)
        settle(ui.app,lambda:bool(find(w,editor)) and find(w,editor).hasActiveFocus())
        for c in 'revised':
            QTest.keyClick(w,c)
        QTest.keyClick(w,Qt.Key_Return)
        settle(ui.app,lambda:resolve_cue_bilingual_parts(b.document.project,b.document.main_timeline[0])[0]=='revised')
        assert resolve_cue_bilingual_parts(b.document.project,b.document.main_timeline[0])[1]=='同一句'
        assert b.command('history.undo',{})
        assert sources(b.document.project)[0]['text']=='同じ夜'


def test_audio_wave_native_fallback_and_drag(ui,tmp_path,monkeypatch):
    b,w=ui.bridge,ui.window
    # The selection fixture spies on transport; use the real player for this test.
    player = b.media_controller
    monkeypatch.setattr(player, 'seek', type(player).seek.__get__(player))
    monkeypatch.setattr(player, 'pause', type(player).pause.__get__(player))
    assert b._adopt_project(paired(2))
    b._entry_mode=b.document.entry_mode='audio'
    b.selected='m0'
    path=tmp_path/'envelope.wav'
    sr=16000
    t=np.arange(sr*4)/sr
    samples=(22000*np.sin(2*np.pi*300*t)*(.2+.8*np.sin(t*2)**2)).astype('<i2')
    with wave.open(str(path),'wb') as wav:
        wav.setparams((1,2,sr,0,'NONE','not compressed'))
        wav.writeframes(samples.tobytes())
    assert b.command('media.open',{'path':str(path)})
    wait_until(lambda:b.media['ready'] and b.media['mediaKind']=='audio',timeout_ms=12000)
    assert b.command('stage.set',{'stage':'review'})
    w.resize(1520,980)
    wait_until(lambda:b._audio_analysis.get('waveform') and b.media['subtitleRows'],timeout_ms=15000)
    navigation = b._mcp_bridge._tool_seek_and_select({'cue_id':'m0', 'time_seconds':.4})
    assert navigation['selected_cue_id'] == 'm0'
    wait_until(lambda: abs(b.media['positionSeconds']-.4)<.015)
    bars=b.audioVisualizerBars(1.2,48)
    assert len(bars)==48 and 0 <= min(bars)<max(bars)<=1
    assert bars!=b.audioVisualizerBars(2.4,48)
    stage=find(w,'audioWaveStage')
    overlay=find(w,'assSubtitleOverlay')
    drag=find(w,'subtitleDragArea')
    assert stage.isVisible() and stage.width()>50 and overlay.isVisible() and drag.isEnabled()
    assert abs(stage.width()/stage.height()-16/9)<.02
    assert b.media['subtitleTextRoleLabel']=='双语'
    assert '同じ夜\n同一句' in b.media['subtitleText']
    assert overlay.property('scriptText')==b.previewAssText
    wait_until(lambda:overlay.property('paintedFrames')>0,timeout_ms=4000)
    b.document.project.settings['libass_preview']=False
    b._changed()
    wait_until(lambda:bool(b.media['subtitleRows']) and not overlay.isVisible())
    plain=find(w,'previewSubtitle_0')
    assert plain.isVisible() and '同じ夜\n同一句' in plain.property('text')
    box=b.media['interactiveCueBoxes'][0]
    px=stage.x()+(box['xNormalized']+box['widthNormalized']/2)*stage.width()
    py=stage.y()+(box['yNormalized']+box['heightNormalized']/2)*stage.height()
    start=drag.mapToScene(QPointF(px,py)).toPoint()
    before=b.document.project.to_dict()
    QTest.mousePress(w,Qt.LeftButton,Qt.NoModifier,start)
    QTest.mouseMove(w,start+QPoint(32,-22),20)
    QTest.mouseRelease(w,Qt.LeftButton,Qt.NoModifier,start+QPoint(32,-22))
    settle(ui.app,lambda:b.document.project.to_dict()!=before)
    assert b.command('history.undo',{})
    assert b.document.project.to_dict()==before
    b.document.project.settings['libass_preview']=True
    b._changed()
    click_at(w,find(w,'reviewToggleFullWidthBtn'))
    settle(ui.app,lambda:find(w,'fullAudioWaveStage') and find(w,'fullAudioWaveStage').isVisible())
    full = find(w,'fullAudioWaveStage')
    native = find(w,'fullPreviewOverlay')
    wait_until(lambda:native.isVisible() and native.property('paintedFrames')>0,timeout_ms=5000)
    assert b.command('media.mute', {'value':True})
    previous = list(full.property('amplitudes'))
    assert b.command('media.play',{})
    wait_until(lambda:b.media['positionSeconds']>.15 and list(full.property('amplitudes'))!=previous,timeout_ms=6000)
    assert b.command('media.pause',{})
