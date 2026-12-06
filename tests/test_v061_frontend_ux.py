"""v0.6.1 UI/UX feedback regression tests (Track B: solid glow, 10 gradients, inline SVG, per-cue drag, anti-flicker, QML controls)."""
from __future__ import annotations

import os
from pathlib import Path
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import QPointF, Qt, QUrl
from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from desktop_qt import fx_studio_helper, review_actions
from desktop_qt.ass_overlay import AssSubtitleOverlay
from desktop_qt.controller import Bridge
from lyricsync.frames import FrameIndex
from lyricsync.model import Mapping, Project, Translation
from tools.qt_event_loop_wait import delay, wait_until

ROOT = Path(__file__).resolve().parents[1]
QML_ROOT = ROOT / "desktop_qt" / "qml"


def _walk(item):
    if item is None:
        return
    yield item
    if hasattr(item, "childItems"):
        for ch in item.childItems():
            yield from _walk(ch)


def _find(root, name):
    return next((it for it in _walk(root) if it.objectName() == name), None)


@pytest.fixture(scope="module")
def qt_app():
    QQuickStyle.setStyle("Basic")
    return QApplication.instance() or QApplication([])


def _make_sample_project() -> Project:
    p = Project()
    p.video = dict(width=1920, height=1080, duration=10.0)
    p.translations = [
        Translation("t0", "连麦睡觉时的温柔嗓音也太会了"),
        Translation("t1", "寝落ち通話の優しめの声もやばいよ"),
    ]
    p.mappings = [
        Mapping("m0", ["t0"], start=0.5, end=4.0, text_role="translation", confirmed=True),
        Mapping("m1", ["t1"], start=0.5, end=4.0, text_role="translation", confirmed=False),
    ]
    p.settings.update(font="Microsoft YaHei", font_size=52, motion=False)
    return p


def test_solid_two_layer_glow_and_top_outline_strip():
    p = _make_sample_project()
    res = fx_studio_helper.apply_glow_layers(
        p,
        target_ids=["m0"],
        scope="selected",
        blur=10.0,
        bord=0.0,
        glow_color="#B58CFF",
        glow_alpha=0,
        top_color="#FFE082",
        strip_top_outline=True,
        offset_x=2.0,
        offset_y=3.0,
    )
    assert res["parent_ids"] == ["m0"]
    assert len(res["created_glow_ids"]) == 1
    gid = res["created_glow_ids"][0]
    fx_map = p.settings["cue_ass_effects"]

    # Bottom solid glow layer must NOT punch a hole with \1a&HFF&
    glow_prefix = fx_map[gid]["prefix_tags"]
    assert "\\1a&HFF&" not in glow_prefix
    assert "\\1a&H00&" in glow_prefix
    assert "\\3a&H00&" in glow_prefix
    assert "\\blur10" in glow_prefix
    assert "\\bord0" in glow_prefix
    assert "\\shad0" in glow_prefix

    # Top L1 layer strips dark border & shadow and gets custom top color
    top_prefix = fx_map["m0"]["prefix_tags"]
    assert "\\bord0" in top_prefix
    assert "\\shad0" in top_prefix
    assert "\\1c&H82E0FF&" in top_prefix

    # Applying glow onto glow child layer resolves idempotently to parent (never nests a 3rd layer)
    res2 = fx_studio_helper.apply_glow_layers(p, target_ids=[gid], scope="cue_ids", blur=14.0)
    assert res2["parent_ids"] == ["m0"]
    assert sum(1 for m in p.mappings if m.id.startswith("glow-")) == 1
    # Orphan glow row with broken/self parent fails closed cleanly
    p.settings["cue_ass_effects"][gid]["effect"] = f"lyria-glow:{gid}"
    with pytest.raises(ValueError, match="发光"):
        fx_studio_helper.apply_glow_layers(p, target_ids=[gid], scope="cue_ids")


def test_gradient_10_presets_no_bloat_and_cps_clean():
    grad_presets = fx_studio_helper.get_fx_presets("grad")
    assert len(grad_presets) >= 10

    raw = "连麦睡觉时的温柔嗓音"
    once = fx_studio_helper.build_char_gradient_text(raw, "#FF9EC4", "#B58CFF", target="1c")
    twice = fx_studio_helper.build_char_gradient_text(once, "#58C4FF", "#FFFFFF", target="1c")
    thrice = fx_studio_helper.build_char_gradient_text(twice, "#FFE082", "#FF7E8A", target="1c")
    assert twice.count("\\1c") == once.count("\\1c") == len(raw)
    assert thrice.count("\\1c") == len(raw)

    # CPS calculation must ignore ASS tags and \p1 vector payloads
    p = _make_sample_project()
    p.mappings[0].text_override = thrice + "{\\p1\\pbo-6}m 0 0 l 40 0 l 40 40 l 0 40{\\p0\\r}"
    meta = review_actions.row_metadata(p, p.mappings[0], p.mappings[0].text_override)
    assert meta["cps"] < 5.0
    assert meta["cpsWarning"] is False


def test_inline_svg_gold_star_and_clean_edit_preserve(qt_app, tmp_path):
    presets = fx_studio_helper.get_svg_presets()
    assert any(item["id"] == "gold_star" for item in presets)
    gold_star = next(item for item in presets if item["id"] == "gold_star")

    inline_res = fx_studio_helper.svg_to_inline_ass(
        gold_star["svg"],
        font_size=52,
        scale_em=0.95,
        primary_color="#FFD452",
        outline_color="#E67E00",
        bord=1.5,
    )
    frag = inline_res["ass_inline"]
    assert "\\p1" in frag
    assert "\\pbo" in frag
    assert "{\\p0\\r}" in frag
    assert "\\pos" not in frag
    assert "\\an" not in frag

    cleaned = fx_studio_helper.clean_display_text("{\\fad(200,200)}连麦测试" + frag, inline_placeholder="[图形]")
    assert cleaned == "连麦测试[图形]"
    assert "m " not in cleaned

    # Editing clean text must preserve gradient & inline SVG icon
    grad_plus_svg = fx_studio_helper.build_char_gradient_text("你好", "#FF9EC4", "#B58CFF") + frag
    edited = fx_studio_helper.preserve_fx_on_clean_edit(grad_plus_svg, "再见[图形]")
    assert "\\p1" in edited and "{\\p0\\r}" in edited
    assert edited.count("\\1c") >= 2
    assert "再" in edited and "见" in edited


def test_independent_cue_move_double_buffer_and_bridge_workflow(qt_app, tmp_path):
    bridge = Bridge(storage_dir=tmp_path / "rec")
    try:
        p = bridge.document.project
        p.video = dict(width=1920, height=1080, duration=6.0)
        p.translations = [Translation("t0", "第一行中文字幕"), Translation("t1", "第二行日文原词")]
        p.mappings = [
            Mapping("m0", ["t0"], start=0.0, end=5.0, text_role="translation", confirmed=True),
            Mapping("m1", ["t1"], start=0.0, end=5.0, text_role="translation", confirmed=False),
        ]
        p.settings.update(font="Microsoft YaHei", font_size=50, subtitle_position="custom", subtitle_height_percent=85.0)
        bridge.media_controller.index = FrameIndex([n * 0.1 for n in range(60)], 6.0)
        bridge.selected = "m0"
        bridge._changed()
        wait_until(lambda: bridge._layout_revision == bridge.document.revision, timeout_ms=5000)
        assert bridge._last_valid_preview_ass
        assert bridge.previewAssText

        # Double-buffering: bump document revision -> previewAssText keeps last valid ASS instead of blinking empty
        bridge.document.touch()
        assert bridge._layout_revision != bridge.document.revision
        assert bridge.previewAssText == bridge._last_valid_preview_ass

        # Apply glow to m0 + insert inline SVG to m0 + insert standalone SVG
        assert bridge.command("ass.applyGlow", {"ids": ["m0"], "blur": 10.0, "bord": 0.0, "glowAlpha": 0, "offsetX": 4, "offsetY": 5})
        assert bridge.command("ass.insertInlineSvg", {"cueId": "m0", "svgPreset": "gold_star", "position": "end"})
        assert bridge.command("ass.insertSvg", {"svgPreset": "heart", "maxSize": 160})
        wait_until(lambda: bridge._layout_revision == bridge.document.revision, timeout_ms=5000)

        svg_row = next(m for m in bridge.document.project.mappings if m.id.startswith("svg-"))
        glow_row = next(m for m in bridge.document.project.mappings if m.id.startswith("glow-"))
        old_global_pct = bridge.document.project.settings["subtitle_height_percent"]

        # Drag only m0 independently: global % must stay untouched, glow follows m0, m1 untouched
        assert bridge.command("subtitle.moveCue", {"cueId": "m0", "x": 640.0, "y": 320.0})
        fx = bridge.document.project.settings["cue_ass_effects"]
        assert bridge.document.project.settings["subtitle_height_percent"] == old_global_pct
        assert "\\pos(640,320)" in fx["m0"]["prefix_tags"]
        assert "\\pos(640,320)" in fx[glow_row.id]["prefix_tags"]
        assert fx[glow_row.id]["offset_x"] == 4.0 and fx[glow_row.id]["offset_y"] == 5.0
        assert "m1" not in fx or "\\pos" not in fx.get("m1", {}).get("prefix_tags", "")

        # Drag standalone SVG independently (re-fetch after transaction commits new draft)
        assert bridge.command("subtitle.moveCue", {"cueId": svg_row.id, "x": 1400.0, "y": 420.0})
        svg_after = next(m for m in bridge.document.project.mappings if m.id == svg_row.id)
        assert "\\pos(1400,420)" in svg_after.text_override
        assert "\\pos(640,320)" in bridge.document.project.settings["cue_ass_effects"]["m0"]["prefix_tags"]
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)


def test_qml_components_and_main_window_v061(qt_app, tmp_path):
    # 1. ColorWheelPopup & LilacSlider direct numeric input
    engine = QQmlApplicationEngine()
    bridge = Bridge(storage_dir=tmp_path / "qmlrec")
    try:
        p = bridge.document.project
        p.video = dict(width=1920, height=1080, duration=4.0)
        p.translations = [Translation("t0", "测试首句")]
        p.mappings = [Mapping("m0", ["t0"], start=0.2, end=2.0, confirmed=True)]
        p.settings.update(motion=False)
        bridge.stage = "review"
        bridge._startup_visible = False
        bridge.selected = "m0"
        bridge._changed()

        engine.rootContext().setContextProperty("bridge", bridge)
        engine.load(QUrl.fromLocalFile(str(QML_ROOT / "Main.qml")))
        assert engine.rootObjects(), "Main.qml failed to load"
        win = engine.rootObjects()[0]
        delay(80)

        # Header controls: streamlined mode entry in panel header + renamed export button without glyph
        assert _find(win.contentItem(), "topReviewModeSwitch") is None
        mode_btn = _find(win.contentItem(), "reviewToggleFullWidthBtn")
        export_btn = _find(win.contentItem(), "exportStageButton")
        assert mode_btn is not None and export_btn is not None
        assert export_btn.property("text") == "导出 / 压制"
        assert export_btn.property("glyph") == ""

        # Four-pane ASS bar default-collapsed behind [FX] toggle & display options menu
        assert _find(win.contentItem(), "fourPaneAssBar") is not None
        assert _find(win.contentItem(), "toggleFourPaneAssBarBtn") is not None
        assert _find(win.contentItem(), "reviewDisplayOptionsBtn") is not None

        # Switch to FullWidthReview via panel header button
        QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, mode_btn.mapToScene(QPointF(mode_btn.width() / 2, mode_btn.height() / 2)).toPoint())
        delay(60)
        assert win.property("fullWidthReview") is True

        # Check FullWidthReview upgrades: removed play-cue, bidirectional split, NoFocus delete, zoom 2.5x, slider input, no emojis
        assert _find(win.contentItem(), "fullPlayCue") is None
        assert _find(win.contentItem(), "fullStagePlayCue") is None
        assert _find(win.contentItem(), "fullVerticalSplit") is not None
        del_btn = _find(win.contentItem(), "fullDeleteBtn")
        assert del_btn is not None and int(del_btn.property("focusPolicy")) == int(Qt.NoFocus)

        fx_tab_bar = _find(win.contentItem(), "fullFxTabBar")
        assert fx_tab_bar is not None
        assert mode_btn.property("text") == "返回四窗"

        zoom25_btn = _find(win.contentItem(), "fullStageZoom25xBtn")
        stage = _find(win.contentItem(), "fullPreviewStage")
        assert zoom25_btn is not None and stage is not None
        QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, zoom25_btn.mapToScene(QPointF(zoom25_btn.width() / 2, zoom25_btn.height() / 2)).toPoint())
        delay(30)
        assert abs(float(stage.property("zoomScale")) - 2.5) < 0.05

        blur_slider = _find(win.contentItem(), "glowBlurSlider")
        blur_input = _find(win.contentItem(), "glowBlurSlider_input")
        alpha_slider = _find(win.contentItem(), "glowAlphaSlider")
        fx_studio_card = _find(win.contentItem(), "assFxStudio")
        assert blur_slider is not None and blur_input is not None and alpha_slider is not None and fx_studio_card is not None
        assert fx_studio_card.property("clip") is True
        assert float(alpha_slider.property("width")) >= 130.0
        assert "horizontalAlignment: TextInput.AlignHCenter" in (QML_ROOT / "LilacSlider.qml").read_text(encoding="utf-8")
        blur_slider.setProperty("value", 0)
        blur_slider.applyNumericValue(14.5)
        assert abs(float(blur_slider.property("value")) - 14.5) < 0.05

        # Multi-select delete calls row.deleteSelected (adds m1 then deletes both via button)
        bridge.command("row.add", {"after": "m0"})
        delay(40)
        ids = [m.id for m in bridge.document.project.mappings]
        assert len(ids) == 2
        bridge.command("row.multiToggle", {"id": ids[0], "selected": True})
        bridge.command("row.multiToggle", {"id": ids[1], "selected": True})
        delay(40)
        assert "删除所选" in str(del_btn.property("text"))
        QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, del_btn.mapToScene(QPointF(del_btn.width() / 2, del_btn.height() / 2)).toPoint())
        delay(60)
        assert len(bridge.document.project.mappings) == 0

        # ColorWheelPopup component loads cleanly
        ccomp = QQmlComponent(engine, QUrl.fromLocalFile(str(QML_ROOT / "ColorWheelPopup.qml")))
        assert ccomp.status() == QQmlComponent.Status.Ready, ccomp.errorString()

        # Overlay visibility repaint hook doesn't raise
        ov = AssSubtitleOverlay()
        ov._repaint_if_ready()
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)
        engine.deleteLater()
        qt_app.processEvents()


def test_desktop_ocr_zip_selector_custom_cache_and_tesseract_url(qt_app, tmp_path, monkeypatch):
    from dataclasses import replace
    from hashlib import sha256
    import shutil
    import sys
    from zipfile import ZipFile
    from PySide6.QtWidgets import QFileDialog
    from desktop_qt import local_alignment_settings, ocr_languages
    from lyricsync import local_models as lm

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "empty-bundle"), raising=False)
    monkeypatch.setattr(shutil, "which", lambda *_a, **_k: None)
    monkeypatch.delenv("LYRIA_OCR_MODELS_DIR", raising=False)
    monkeypatch.delenv("LYRIA_TESSERACT_DIR", raising=False)

    custom_cache = tmp_path / "custom-model-cache"
    monkeypatch.setenv("LYRIA_SPLIT_MODEL_CACHE", str(custom_cache))

    # Pinned small fixture ZIP for ppocr-v4
    orig_spec = lm.CATALOG["ppocr-v4"]
    payloads = {item.name: b"ocr-fixture:" + item.name.encode("utf-8") for item in orig_spec.files}
    small_spec = replace(
        orig_spec,
        files=tuple(lm.ModelFile(name, len(data), sha256(data).hexdigest()) for name, data in payloads.items()),
    )
    monkeypatch.setitem(lm.CATALOG, "ppocr-v4", small_spec)

    zip_path = tmp_path / "lyria-ppocr-v4.zip"
    with ZipFile(zip_path, "w") as zf:
        for name, data in payloads.items():
            zf.writestr(name, data)

    bridge = Bridge(storage_dir=tmp_path / "storage")
    engine = QQmlApplicationEngine()
    warnings = []
    engine.warnings.connect(lambda items: warnings.extend(str(w.toString()) for w in items))
    try:
        # Slim initial state before importing any OCR bundle
        assert bridge.state["ocrReady"] is False
        assert bridge.state["capabilities"]["ocr"] is False
        assert bridge.state["modelCenter"]["cacheRoot"] == str(custom_cache)

        # Configure custom cache path explicitly via bridge command
        custom_cache2 = tmp_path / "chosen-cache-dir"
        custom_cache2.mkdir()
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(custom_cache2))
        assert bridge.command("models.chooseDir", {}) is True
        assert local_alignment_settings.effective_cache_root(bridge.storage_dir) == str(custom_cache2.resolve())
        assert bridge.state["modelCenter"]["cacheRoot"] == str(custom_cache2.resolve())

        # Save optional HTTPS Tesseract archive URL (and reject plain HTTP)
        assert bridge.command("models.setTesseractUrl", {"url": "http://insecure.example/tess.zip"}) is False
        assert "https://" in bridge.state["error"]
        tess_https = "https://github.com/tesseract-ocr/tesseract/releases/download/v1/lyria-tesseract-win64.zip"
        assert bridge.command("models.setTesseractUrl", {"url": tess_https}) is True
        assert bridge.state["modelCenter"]["tesseractArchiveUrl"] == tess_https
        assert local_alignment_settings.effective_tesseract_archive_url(bridge.storage_dir) == tess_https

        # Trigger ZIP selector via models.importZip -> installs into custom_cache2/ocr-models and flips ocrReady -> True
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(zip_path), "OCR 组件压缩包 (*.zip)"))
        assert bridge.command("models.importZip", {"modelId": "ppocr-v4"}) is True
        wait_until(lambda: bool(bridge.state["ocrReady"]) and not bridge.state["modelCenter"]["task"]["running"], timeout_ms=5000)

        assert bridge.state["capabilities"]["ocr"] is True
        card_v4 = next(m for m in bridge.state["modelCenter"]["models"] if m["id"] == "ppocr-v4")
        assert card_v4["ready"] is True and card_v4["isOcrBundle"] is True
        assert (custom_cache2 / "ocr-models" / "ch_PP-OCRv4_det_infer.onnx").is_file()

        langs = ocr_languages.language_options("rapidocr", "ppocrv4", tmp_path / "empty-res", cache_root=custom_cache2)
        assert ("日语与英语", "jpn+eng") in langs

        # Unified model names & descriptions across all 8 entries (no stale "可选组件" / "释放安装包体积")
        all_cards = bridge.state["modelCenter"]["models"]
        assert len(all_cards) == 8
        for card in all_cards:
            assert "可选组件" not in card["title"] and "可选组件" not in card["desc"]
            assert "释放安装包体积" not in card["title"] and "释放安装包体积" not in card["desc"]

        # Load Main.qml, open ModelDownloadPage, confirm unified Tesseract card (no URL bar) and Esc back works
        bridge.document.project.settings.update(motion=False)
        bridge.stage = "review"
        bridge._startup_visible = False
        bridge._changed()
        engine.rootContext().setContextProperty("bridge", bridge)
        engine.load(QUrl.fromLocalFile(str(QML_ROOT / "Main.qml")))
        assert engine.rootObjects()
        win = engine.rootObjects()[0]
        win.setProperty("workspace", "models")
        delay(80)
        assert not warnings, f"Unexpected QML warnings on models workspace: {warnings}"
        assert _find(win.contentItem(), "importZip_ppocr-v4") is not None
        assert _find(win.contentItem(), "importFolder_ppocr-v4") is not None
        assert _find(win.contentItem(), "downloadModel_tesseract-ocr-win64") is not None
        assert _find(win.contentItem(), "tesseractArchiveUrlInput") is None
        assert _find(win.contentItem(), "saveTesseractUrlBtn") is None
        QTest.keyClick(win, Qt.Key_Escape)
        delay(60)
        assert win.property("workspace") == "make"
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)
        engine.deleteLater()
        qt_app.processEvents()


def test_tesseract_public_upstream_stream_download_and_sibling_ocr_receipt(qt_app, tmp_path, monkeypatch):
    from dataclasses import replace
    from hashlib import sha256
    from io import BytesIO
    import lzma
    import shutil
    import struct
    import sys
    from zipfile import ZipFile
    from PySide6.QtWidgets import QDialog, QLabel, QPushButton
    from desktop_qt import split_dialog
    from lyricsync import local_models as lm

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    meipass = tmp_path / "frozen-meipass"
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)
    monkeypatch.setattr(shutil, "which", lambda *_a, **_k: None)
    for var in ("LYRIA_OCR_MODELS_DIR", "LYRIA_TESSERACT_DIR", "LYRIA_TESSERACT_ARCHIVE_URL"):
        monkeypatch.delenv(var, raising=False)

    # 1. Public-source streaming NSIS extraction without any archive_url
    orig_tess = lm.CATALOG["tesseract-ocr-win64"]
    tess_payloads = {item.name: (b"TESS-FIXTURE:" + item.name.encode("utf-8")) for item in orig_tess.files}
    small_tess = replace(
        orig_tess,
        files=tuple(lm.ModelFile(name, len(data), sha256(data).hexdigest()) for name, data in tess_payloads.items()),
    )
    monkeypatch.setitem(lm.CATALOG, "tesseract-ocr-win64", small_tess)

    lzma_patch = meipass / "resources" / "windows-runtime" / "liblzma-5.dll"
    lzma_patch.parent.mkdir(parents=True, exist_ok=True)
    lzma_patch.write_bytes(tess_payloads["liblzma-5.dll"])

    solid = bytearray()
    dummy = b"unused-nsis-installer-payload"
    solid += struct.pack("<I", len(dummy)) + dummy
    for item in small_tess.files:
        if item.name not in lm._TESSDATA_LANG_FILES and item.name != lm._TESSERACT_PATCHED_LZMA:
            raw = tess_payloads[item.name]
            solid += struct.pack("<I", len(raw)) + raw
    filters = [{"id": lzma.FILTER_LZMA1, "lc": 3, "lp": 0, "pb": 2, "dict_size": 1 << 16}]
    comp = lzma.compress(bytes(solid), format=lzma.FORMAT_RAW, filters=filters)
    props = (2 * 5 + 0) * 9 + 3
    lzma_hdr = bytes([props]) + struct.pack("<I", 1 << 16)
    arch_size = 28 + len(lzma_hdr) + len(comp)
    fh = struct.pack("<II12sII", 0, 0xdeadbeef, b"NullsoftInst", 128, arch_size)
    setup_bytes = (b"MZ" + b"\x00" * 62) + fh + lzma_hdr + comp
    setup_pin = lm.ModelFile(lm._TESSERACT_SETUP_FILE.name, len(setup_bytes), sha256(setup_bytes).hexdigest())
    monkeypatch.setattr(lm, "_TESSERACT_SETUP_FILE", setup_pin)

    by_url = {}
    for u in lm._tesseract_upstream_urls(lm._TESSERACT_SETUP_URL, "mirror"):
        by_url[u] = setup_bytes
    for rel in lm._TESSDATA_LANG_FILES:
        for u in lm._tesseract_upstream_urls(lm._TESSDATA_FAST_BASE + Path(rel).name, "mirror"):
            by_url[u] = tess_payloads[rel]

    class _Reply(BytesIO):
        status = 200
        def __init__(self, raw, url):
            super().__init__(raw)
            self.url = url
            self.headers = {"Content-Length": str(len(raw))}
        def geturl(self): return self.url
        def getcode(self): return self.status

    class _FakeOpener:
        def open(self, req, timeout):
            return _Reply(by_url[req.full_url], req.full_url)

    cache = tmp_path / "public-cache"
    monkeypatch.setenv("LYRIA_SPLIT_MODEL_CACHE", str(cache))
    mgr = lm.ModelManager(cache)
    installed = mgr.download("tesseract-ocr-win64", source="mirror", opener=_FakeOpener())
    assert installed == mgr.verify("tesseract-ocr-win64")
    assert mgr.status("tesseract-ocr-win64")["verification_cached"] is True
    for name, raw in tess_payloads.items():
        assert (installed / name).read_bytes() == raw
    assert not list(cache.glob(".download-*"))
    assert not list(cache.glob("*.lock"))

    # 2. Installing ppocr-v6 alongside ppocr-v4 keeps both verification receipts valid
    for mid in ("ppocr-v4", "ppocr-v6"):
        spec = lm.CATALOG[mid]
        p_map = {f.name: b"onnx:" + f.name.encode("utf-8") for f in spec.files}
        monkeypatch.setitem(lm.CATALOG, mid, replace(spec, files=tuple(
            lm.ModelFile(k, len(v), sha256(v).hexdigest()) for k, v in p_map.items()
        )))
        zpath = tmp_path / f"{mid}.zip"
        with ZipFile(zpath, "w") as zf:
            for k, v in p_map.items():
                zf.writestr(k, v)
        mgr.import_zip(zpath, mid)
    assert mgr.status("ppocr-v4")["verification_cached"] is True
    assert mgr.status("ppocr-v6")["verification_cached"] is True

    # 3. Split dialog lays out all 8 items directly with unified names and one-click download buttons
    bridge = Bridge(storage_dir=tmp_path / "dialog-storage")
    seen_buttons = []
    seen_texts = []
    def fake_exec(self_dialog):
        seen_buttons.extend(b.objectName() for b in self_dialog.findChildren(QPushButton) if b.objectName().startswith("guideDownload_"))
        seen_texts.extend(lbl.text() for lbl in self_dialog.findChildren(QLabel))
        return int(QDialog.DialogCode.Accepted)
    monkeypatch.setattr(QDialog, "exec", fake_exec)
    try:
        split_dialog.guide(bridge, "settings")
        assert len(seen_buttons) == 8
        for expected_id in ("ppocr-v4", "ppocr-v6", "tesseract-ocr-win64", "nextfire-ja-latn", "uvr-mdx-inst-hq3", "uvr-mdx-inst-hq1", "qwen3-fa-hf", "qwen3-asr-hf"):
            assert f"guideDownload_{expected_id}" in seen_buttons
        joined = "\n".join(seen_texts)
        assert "可选组件" not in joined and "释放安装包体积" not in joined
        assert "已准备" in joined
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)
