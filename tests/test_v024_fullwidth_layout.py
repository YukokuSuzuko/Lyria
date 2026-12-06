from pathlib import Path
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from test_qt_phase1_preview_workspace import ui, application
from test_qt_preview_visibility import find, install_cues
from tools.qt_event_loop_wait import delay, wait_until

def test_outer_split_does_not_persist_audio_height():
    qml=(Path(__file__).parents[1]/'desktop_qt/qml/Main.qml').read_text(encoding='utf-8')
    outer=qml.split('id: verticalSplit',1)[1].split('handle: Rectangle',1)[0]
    assert 'audioHeight:' not in outer
    assert 'SplitView.fillHeight: !window.narrow' not in qml

@pytest.mark.parametrize('role,name',[('translation','fullTranslation_m0'),('source_import','fullSource_m0')])
def test_full_width_edit_then_project_undo_updates_text(ui,role,name):
    ui.window.resize(1400,800)
    p=install_cues(ui,entries=[(0.,2.,'Original')])
    p.mappings[0].text_role=role
    p.mappings[0].text_override='Original'
    ui.bridge._changed()
    ui.window.setProperty('fullWidthReview',True)
    panel=find(ui,'fullWidthReviewWorkspace')
    panel.forceActiveFocus()

    def visible_text():
        cell = find(ui, name)
        if cell is not None:
            return next((item.property('text') for item in cell.childItems()
                         if item.isVisible() and item.metaObject().className().startswith('QQuickText')), None)

    wait_until(lambda: visible_text() == 'Original')
    QTest.keyClick(ui.window, Qt.Key_F2)
    wait_until(lambda: panel.property('editingCueId') == 'm0' and
               ui.window.activeFocusItem() is not None and ui.window.activeFocusItem().inherits('QQuickTextEdit'))
    editor = ui.window.activeFocusItem()
    cell = find(ui, name)
    owner = editor
    while owner and owner != cell:
        owner = owner.parentItem()
    assert cell and owner == cell and editor.hasActiveFocus() and not editor.property('readOnly')
    assert panel.property('editingCol') == ('source' if role == 'source_import' else 'main')
    assert editor.property('text') == 'Original'
    QTest.keyClick(ui.window, Qt.Key_A, Qt.ControlModifier)
    assert editor.property('selectedText') == 'Original'
    # Use Qt's keyboard path with explicit event text (QTest's QWindow
    # overload synthesizes lowercase text here even for Shift+E on Windows).
    for char in 'Edited':
        key = getattr(Qt.Key, 'Key_' + char.upper())
        modifiers = Qt.ShiftModifier if char.isupper() else Qt.NoModifier
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QCoreApplication.sendEvent(ui.window, QKeyEvent(kind, key, modifiers, char))
    assert editor.property('text') == 'Edited'
    # Source text commits with Enter; translation text commits while typing.
    QTest.keyClick(ui.window, Qt.Key_Return if role == 'source_import' else Qt.Key_Escape)
    wait_until(lambda: not panel.property('editingCueId') and visible_text() == 'Edited')
    assert not ui.window.property('textFocus')
    assert ui.bridge.command('history.undo',{})
    wait_until(lambda: visible_text() == 'Original')
    assert ui.bridge.command('history.redo',{})
    wait_until(lambda: visible_text() == 'Edited')

def test_workspace_hold_never_persists_or_freezes_minimum_audio(ui):
    from test_qt_dev4_spectrum_timeline import evaluate
    ui.window.resize(1600,1200)
    install_cues(ui,entries=[(0.,2.,'Original')])
    ui.bridge._audio_analysis=dict(status='loading',durationSeconds=2.)
    ui.bridge.audioAnalysisChanged.emit();ui.bridge.stateChanged.emit();delay(150)
    timeline=find(ui,'frameTimeline')
    assert not ui.bridge.state['workspaceLayout']['audioHeightExplicit']
    # The minimum-sized state must remain responsive when space returns.
    timeline.setProperty('resizingAudioHeight',36.)
    assert timeline.property('audioHeight')==36.
    evaluate(timeline,'holdAudioHeightForWorkspaceResize()')
    assert timeline.property('workspaceAudioHeight')==-1.
    timeline.setProperty('resizingAudioHeight',-1.)
    assert timeline.property('audioHeight')>36.
    evaluate(timeline,'holdAudioHeightForWorkspaceResize()')
    assert timeline.property('workspaceAudioHeight')==timeline.property('audioHeight')
    assert not ui.bridge.state['workspaceLayout']['audioHeightExplicit']
    # A genuine window resize returns to automatic budget fitting.
    ui.window.resize(1600,1100);delay(80)
    assert timeline.property('workspaceAudioHeight')==-1.
    assert not ui.bridge.state['workspaceLayout']['audioHeightExplicit']
