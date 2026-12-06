"""Offscreen OCR settings. Hardware enumeration does not prove GPU inference."""
import sys

import pytest
from PySide6.QtWidgets import QDialog,QComboBox,QLabel
from test_dev5_feedback_navigation import app,bridge
from desktop_qt.dialogs import ocr_settings


@pytest.mark.parametrize('frozen', [True, False], ids=['portable-directml', 'source-ort'])
def test_tesseract_locks_cpu_and_rapidocr_restores_selected_device(bridge,monkeypatch,frozen):
    monkeypatch.setattr(sys, 'frozen', frozen, raising=False)
    monkeypatch.setattr('lyricsync.split_profiles.ACTIVE','directml')
    bridge.document.project.settings['ocr_device']='directml'
    before=bridge.document.snapshot()
    def inspect(dialog):
        engine=dialog.findChild(QComboBox,'ocrEngine')
        device=dialog.findChild(QComboBox,'ocrComputeDevice')
        assert device.currentData()=='directml' and device.isEnabled()
        assert device.currentText()=='显卡加速（DirectML）'
        engine.setCurrentIndex(engine.findData('tesseract'))
        assert device.currentData()=='cpu' and not device.isEnabled()
        engine.setCurrentIndex(engine.findData('rapidocr'))
        assert device.currentData()=='directml' and device.isEnabled()
        cuda = device.findData('cuda')
        hint=dialog.findChild(QLabel,'ocrDeviceAvailability')
        assert 'CUDAExecutionProvider' in hint.toolTip() and 'CUDA' not in hint.text()
        assert '单帧' in dialog.findChild(QLabel,'ocrSamplingHint').text()
        if frozen:
            # A portable DirectML extension does not authorize CUDA just because ORT lists it.
            assert cuda == -1
        else:
            # The source runtime follows actual ORT enumeration (the original dev10 contract).
            assert cuda >= 0 and device.itemText(cuda) == '显卡加速（CUDA）'
            device.setCurrentIndex(cuda)
            engine.setCurrentIndex(engine.findData('tesseract'))
            assert device.currentData() == 'cpu' and not device.isEnabled()
            engine.setCurrentIndex(engine.findData('rapidocr'))
            assert device.currentData() == 'cuda' and device.isEnabled()
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(QDialog,'exec',inspect)
    assert not ocr_settings(bridge,['CPUExecutionProvider','DmlExecutionProvider','CUDAExecutionProvider'])
    assert bridge.document.snapshot()==before


def test_initial_tesseract_stale_gpu_saves_cpu(bridge,monkeypatch):
    bridge.document.project.settings.update(engine='tesseract',ocr_device='cuda')
    def inspect(dialog):
        device=dialog.findChild(QComboBox,'ocrComputeDevice')
        assert device.currentData()=='cpu' and not device.isEnabled()
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(QDialog,'exec',inspect)
    assert ocr_settings(bridge,['CPUExecutionProvider','CUDAExecutionProvider'])
    assert bridge.document.project.settings['ocr_device']=='cpu'
