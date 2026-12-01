"""Offscreen task state checks; no model inference is claimed."""
import time
import pytest
from test_dev9_readings_dialog import app, dialog, wait
from lyricsync.local_models import QWEN

@pytest.mark.parametrize('action',['probe','install_runtime','prepare','download','import_folder','verify','reading_probe','reading_install','readings','asr'])
@pytest.mark.parametrize('fail',[False,True])
def test_task_controls_match_running_operation_and_restore_idle(app,tmp_path,action,fail):
    d=dialog(tmp_path)
    d.show()
    app.processEvents()
    model=d.alignment_model.currentData()
    released=[]
    def work(cancel,progress):
        while not released and not cancel():
            time.sleep(.005)
        if fail:
            raise RuntimeError('controlled test failure')
        return {}
    d._start_task(work,action=action)
    try:
        app.processEvents()
        assert not d.progress.isHidden()
        assert not d.cancel_task.isHidden() and d.cancel_task.isEnabled()
        assert d.pause_task.isHidden()==(action!='download')
        assert d.pause_task.isEnabled()==(action=='download')
        assert d.resume_task.isHidden() and not d.resume_task.isEnabled()
        assert not d.manage_alignment_model.isEnabled() and not d.alignment_model.isEnabled()
    finally:
        released.append(True)
        wait(app,lambda:d._task is None)
        app.processEvents()
    assert d.progress.isHidden() and d.cancel_task.isHidden() and d.pause_task.isHidden()
    assert d.manage_alignment_model.isEnabled() and d.alignment_model.isEnabled()
    assert d.alignment_model.currentData()==model
    d.close()

def test_qwen_does_not_prompt_for_nextfire_readings(app,tmp_path):
    from lyricsync.local_models import NEXTFIRE
    d=dialog(tmp_path)
    d.alignment_model.setCurrentIndex(d.alignment_model.findData(QWEN.id))
    d._preflight()
    assert d.review_readings.isHidden() and d.reading_group.isHidden()
    assert not d.reading_group.isEnabled() and not d.reading_tool.isEnabled()
    d.alignment_model.setCurrentIndex(d.alignment_model.findData(NEXTFIRE.id))
    assert not d.review_readings.isHidden() and d.reading_group.isHidden()
    d.review_readings.click()
    assert not d.reading_group.isHidden() and d.reading_group.isEnabled()
    d.close()


def test_long_errors_preserve_management_button_geometry_and_full_text(app,tmp_path):
    from PySide6.QtCore import QPoint
    d=dialog(tmp_path);d.tabs.setCurrentWidget(d.manage_scroll);d.show();app.processEvents()
    buttons=[d.reading_probe,d.reading_install,d.probe_button,d.install_runtime_button,d.cancel_task]
    geometry=lambda:[(b.mapTo(d,QPoint(0,0)),b.size()) for b in buttons]
    before=geometry();heights=(d.runtime_status.height(),d.reading_tool_status.height())
    error='完整错误说明 abc 0123456789\n'*100
    d.runtime_status.setText(error);d.reading_tool_status.setText(error)
    for _ in range(5):app.processEvents()
    assert geometry()==before
    assert heights==(d.runtime_status.height(),d.reading_tool_status.height())
    assert d.runtime_status.text()==error and d.reading_tool_status.text()==error
    assert d.runtime_status.verticalScrollBar().maximum()>0


def test_diagnostic_export_is_explicit_transient_and_cancelable(app,tmp_path,monkeypatch):
    from PySide6.QtWidgets import QMessageBox,QFileDialog
    from desktop_qt.local_alignment_settings import clean
    d=dialog(tmp_path)
    assert 'diagnostic_export_path' not in d._raw_options()
    monkeypatch.setattr(d,'_question',lambda *a:QMessageBox.StandardButton.Yes)
    chosen=str(tmp_path/'private.json')
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(chosen,'JSON'))
    d._choose_diagnostic_export();assert d._raw_options()['diagnostic_export_path']==chosen
    assert 'diagnostic_export_path' not in clean(d._raw_options())
    d._clear_diagnostic_export();assert 'diagnostic_export_path' not in d._raw_options()
