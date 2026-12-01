"""Windows entry point regressions for the v0.6.4 audio workflow."""
from pathlib import Path
import subprocess
import pytest
from PySide6.QtCore import Qt
from lyricsync.export import validate_project
from lyricsync.japanese_readings import invalid_reading_rows
from lyricsync.model import Project, Mapping
from lyricsync.project_document import ProjectDocument, load_document
from desktop_qt.local_alignment_dialog import LocalAlignmentDialog
from test_qt_entry_initialization_dev5 import bridge, ready, settled, wait
from test_dev10_alignment_completion import run_result


@pytest.mark.parametrize('ext', ['mp4','wav'])
def test_media_only_stays_at_import(bridge, tmp_path, ext):
    ffmpeg=Path(__file__).resolve().parents[1]/'resources/ffmpeg.exe'
    media=tmp_path/('song.'+ext)
    args=['-f','lavfi','-i','sine=frequency=330:duration=1']
    if ext=='mp4':
        args += ['-f','lavfi','-i','color=black:s=160x90:d=1','-c:v','libx264','-shortest']
    subprocess.run([str(ffmpeg),'-nostdin','-loglevel','error',*args,str(media)],check=True)
    assert bridge.command('project.newEntry',{'mode':'audio'})
    assert bridge.command('media.open',{'path':str(media)})
    wait(lambda:bridge.media['ready'])
    assert bridge.stage=='import'
    assert not bridge.document.main_timeline
    lyrics=tmp_path/'original.txt'
    lyrics.write_text('月の歌\n夜の星',encoding='utf8')
    assert bridge.command('input.import',{'role':'source','path':str(lyrics)})
    settled(bridge)
    assert len(bridge.document.project.lyrics)==2


def test_valid_automatic_timing_can_export_without_human_lock(bridge,tmp_path):
    ready(bridge,'audio')
    path=tmp_path/'original.txt'
    path.write_text('月の歌\n夜の星',encoding='utf8')
    assert bridge.command('input.import',{'role':'source','path':str(path)})
    settled(bridge)
    run_result(bridge);settled(bridge)
    p=bridge.document.project
    assert len(p.mappings)==2 and all(m.start is not None for m in p.mappings)
    assert all(not m.confirmed and not m.locked for m in p.mappings)
    assert validate_project(p)==[]
    assert bridge.state['exportReadyCount']==2 and bridge.state['confirmedCount']==0
    out=tmp_path/'formal.srt'
    assert bridge.command('export.ass',{'format':'srt','path':str(out),'directSrt':True})
    settled(bridge)
    assert '月の歌' in out.read_text('utf-8-sig')
    saved=tmp_path/'automatic.lyria'
    assert bridge.command('project.saveAs',{'path':str(saved)})
    settled(bridge)
    assert validate_project(load_document(saved).project)==[]


def test_rerun_keeps_conflicts_without_automatic_dialog(bridge,monkeypatch):
    ready(bridge,'audio')
    p=bridge.document.project
    p.mappings=[Mapping('mine',[],start=.3,end=.6,text_override='edited',human_edited=True,locked=True)]
    bridge._changed()
    before=p.to_dict()
    opened=[]
    monkeypatch.setattr(bridge,'_offer_vocal_application',lambda *args:opened.append(True))
    run_result(bridge);settled(bridge)
    assert opened==[]
    assert bridge.document.project.to_dict()==before
    assert len(bridge.document.source_candidates)==1


def test_four_valid_unchecked_readings_are_optional_and_batchable(bridge,tmp_path):
    d=LocalAlignmentDialog(ProjectDocument(Project()),initial_options={'cache_root':str(tmp_path),'reading_tool':'manual'})
    rows=[dict(id=str(i),text=text,reading=reading,generated_reading=reading,reading_origin='automatic_suggestion') for i,(text,reading) in enumerate(zip(('月','歌','空','夜'),('tsuki','uta','sora','yoru')))]
    d._sync_readings(rows)
    d._reading_changed()
    assert not invalid_reading_rows(d._current_readings())
    soft=dict(rows[0],reading_issues=[{'kind':'annotation','requires_review':True,'message':'optional'}])
    assert not invalid_reading_rows([soft],include_optional=False)
    assert invalid_reading_rows([dict(soft,reading='歌')],include_optional=False)
    assert all(d.reading_table.item(i,3).checkState()==Qt.Unchecked for i in range(4))
    assert '4 句' in d.reading_confirm_all.text()
    d.reading_confirm_all.click()
    assert all(d.reading_table.item(i,3).checkState()==Qt.Checked for i in range(4))
    assert '0 句' in d.reading_confirm_all.text() and not d.reading_confirm_all.isEnabled()
    d.close()


def test_partial_invalidated_and_copied_timing_still_require_action(bridge,tmp_path):
    from copy import deepcopy
    from lyricsync.export import ready_for_final_export
    ready(bridge,'audio')
    path=tmp_path/'two.txt';path.write_text('歌\n空',encoding='utf8')
    assert bridge.command('input.import',{'role':'source','path':str(path)})
    settled(bridge);run_result(bridge,valid=1);settled(bridge)
    p=bridge.document.project
    timed,missing=p.mappings
    assert ready_for_final_export(p,timed) and not ready_for_final_export(p,missing)
    assert missing.start is None and validate_project(p)
    original_id=timed.id
    assert bridge.command('row.edit',{'id':original_id,'text':'修改演唱原文'})
    assert bridge.command('history.undo',{})
    p=bridge.document.project
    timed=p.mappings[0]
    assert timed.id==original_id and ready_for_final_export(p,timed)
    timed.end+=.1
    assert not ready_for_final_export(p,timed)
    forged=deepcopy(p.mappings[1])
    forged.start=.2;forged.end=.8;forged.method='candidate_vocal'
    assert not ready_for_final_export(p,forged)
