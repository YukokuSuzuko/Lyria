"""Comprehensive Lyria v0.7.2 full regression suite:
- User Feedback U1..U6 (Shortcuts dialog layout, AE+PR+Aegisub conflict center & custom overrides,
  Detached floating video window, lossless ASS karaoke import with leading rests & karaskel ruby,
  dirty-rect libass zero-alloc rendering & previewQuality tiers, 0.25x..2.0x variable playback speed)
- Astra Audit (6 High + 9 Medium + 3 Static Defense, including real compiled C# LyriaUpdater & SetupStub)
- Carbon Handoff (P0/P1/P2 karaoke export routing, furigana_dual bilingual/KTV/effective_x/FX,
  guarded B-key sequential tap push-forward, Pinyin/Jyutping/Romaji ruby, graphemeSplitOffsets,
  inline timeline syllable bar, 1280px single-row timeline header, CommandPalette startup/Pinyin search,
  ActionButton rollTextOnChange default false).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

import numpy as np
from PySide6.QtCore import QMetaObject, QObject, QPointF, QUrl, Qt
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import pytest

QQuickStyle.setStyle("Basic")

import lyricsync
from desktop_qt.controller import Bridge
from desktop_qt.playback_clock import AudioPositionClock
from desktop_qt.shortcut_registry import find_binding_conflicts, load_ui_preferences, resolve_shortcuts
from lyricsync import editing, export, importing, karaoke, subtitles
from lyricsync.candidate_tracks import apply_plan, candidate_from_project, capture_source, install_candidate, prepare_apply
from lyricsync.libass_renderer import LibassRenderer
from lyricsync.model import Lyric, Mapping, Project, Translation
from lyricsync.portable_profile import is_museum_archive, profiles_root
from lyricsync.project_document import ProjectDocument, load_document, recovery_file_path, safe_document_file_key, write_document
from lyricsync.split_environment import _within_museum_tree
from lyricsync.storage import confined_storage_file
from tools.qt_event_loop_wait import delay

ROOT = Path(__file__).resolve().parents[1]
QML_ROOT = ROOT / "desktop_qt" / "qml"
CSC_EXE = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


def _find(root: QObject, object_name: str):
    if root.objectName() == object_name:
        return root
    found = root.findChild(QObject, object_name)
    if found is not None:
        return found
    if isinstance(root, QQuickWindow):
        ci = root.contentItem()
        if ci is not None:
            return _find_item(ci, object_name)
    if isinstance(root, QQuickItem):
        return _find_item(root, object_name)
    return None


def _find_item(item: QQuickItem, name: str):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        res = _find_item(child, name)
        if res is not None:
            return res
    return None


def _click_item(window: QQuickWindow, item: QQuickItem) -> None:
    center = item.mapToScene(QPointF(item.width() / 2.0, item.height() / 2.0))
    pt = center.toPoint()
    QTest.mouseMove(window, pt)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt)
    QApplication.processEvents()


# ---------------------------------------------------------------------------
# 1. Lossless ASS Karaoke Import (U4) + Early Line-Start Silence (Astra Med #6)
# ---------------------------------------------------------------------------
def test_v072_lossless_ass_karaoke_import_leading_rest_karaskel_and_roundtrip(qt_app, tmp_path):
    ass_content = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Microsoft YaHei,54,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,0,2,20,20,36,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 2,0:00:01.00,0:00:06.00,Default,,0,0,0,,{\\fad(150,200)\\blur2}{\\kf351}{\\kf42}星|<ほし{\\kf58}空|<ぞら{\\kf49}
"""
    ass_file = tmp_path / "ktv_sample.ass"
    ass_file.write_text(ass_content, encoding="utf-8")

    bridge = Bridge(storage_dir=tmp_path / "ass_imp_store")
    try:
        assert bridge.command("editor.start", {"mode": "edit"})
        assert bridge.command("input.import", {"path": str(ass_file), "role": "translation"})
        for _ in range(60):
            if not (bridge.state.get("task") or {}).get("running") and bridge.document.project.mappings:
                break
            delay(25)
        if bridge.stage != "review":
            assert bridge.command("editor.continue", {})
        proj = bridge.document.project
        assert len(proj.mappings) == 1
        m = proj.mappings[0]
        assert proj.settings.get("karaoke_export_mode") == "inline_kf"
        assert proj.settings.get("karaoke_tag") == "kf"

        # Visual override prefix preserved in cue_ass_effects without \kf pollution
        fx = proj.settings["cue_ass_effects"][m.id]
        assert fx["layer"] == 2
        assert r"\fad(150,200)" in fx["prefix_tags"]
        assert r"\blur2" in fx["prefix_tags"]
        assert r"\kf" not in fx["prefix_tags"]

        # Leading {\kf351} preserved as 3.51s rest before "星", plus trailing 0.49s rest
        units = m.karaoke_units
        assert [u["kind"] for u in units] == ["rest", "lyric", "lyric", "rest"]
        assert abs(units[0]["start"] - 1.00) < 1e-3 and abs(units[0]["end"] - 4.51) < 1e-3
        assert units[1]["text"] == "星" and units[1]["ruby"] == "ほし"
        assert abs(units[1]["start"] - 4.51) < 1e-3 and abs(units[1]["end"] - 4.93) < 1e-3
        assert units[2]["text"] == "空" and units[2]["ruby"] == "ぞら"
        assert abs(units[2]["start"] - 4.93) < 1e-3 and abs(units[2]["end"] - 5.51) < 1e-3
        assert abs(units[3]["end"] - 6.00) < 1e-3
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)

    # Astra Med #6: Advancing sentence in-point earlier than first lyric unit preserves leading silence
    lyric_only = [dict(u, index=i) for i, u in enumerate(u for u in units if u["kind"] == "lyric")]
    inline_early = karaoke.render_ass_inline_karaoke(lyric_only, tag="kf", line_start=1.00, line_end=6.00)
    assert inline_early.startswith(r"{\k351}{\kf42}星{\kf58}空{\k49}")
    templ_early = karaoke.render_ass_aegisub_templater(lyric_only, tag="kf", line_start=1.00, line_end=6.00)
    assert templ_early.startswith(r"{\k351}{\kf42}星|<ほし{\kf58}空|<ぞら{\k49}")


# ---------------------------------------------------------------------------
# 2. Karaoke Track Ownership, Stale/Merge Safety & Monolingual KTV Routing
#    (Astra High #3, #4, Med #6 + Carbon P0-1, P0-2, P1-1, P1-2)
# ---------------------------------------------------------------------------
def test_v072_karaoke_language_ownership_merge_safety_and_monolingual_ktv(tmp_path):
    p = Project()
    p.video = {"width": 1920, "height": 1080, "duration": 12.0}
    p.lyrics = [Lyric("l0", "夜空の星", 1.0, 4.0)]
    p.translations = [Translation("t0", "夜空中的星辰")]
    m0 = Mapping("m0", ["t0"], lyric_ids=["l0"], start=1.0, end=4.0, confirmed=True)
    m0.karaoke_units = karaoke.build_even_karaoke_units("夜空の星", 1.0, 4.0, language="ja")
    p.mappings = [m0]
    p.settings["karaoke_export_mode"] = "inline_kf"
    p.settings["karaoke_tag"] = "kf"

    # Astra High #3: Explicit "main" (仅当前主轨) must output Chinese translation, NEVER Japanese syllables!
    ass_main = export.render_project_ass(p, content_mode="main")
    assert "夜空中的星辰" in ass_main
    assert "夜空の星" not in ass_main
    assert r"\kf" not in ass_main

    # Bilingual source-first sweeps Japanese AND preserves Chinese translation
    ass_bi_src = export.render_project_ass(p, content_mode="bilingual_source_first")
    assert r"\kf" in ass_bi_src and "夜空中的星辰" in ass_bi_src

    # Astra Med #6 + Carbon P0-2: furigana_dual respects bilingual_source_first vs bilingual_trans_first + \pos + FX
    p.settings["karaoke_export_mode"] = "furigana_dual"
    p.settings["cue_ass_effects"] = {"m0": {"prefix_tags": r"{\pos(920,860)\fad(120,120)}"}}
    dual_src_first = export.render_project_ass(p, content_mode="bilingual_source_first")
    dual_tr_first = export.render_project_ass(p, content_mode="bilingual_trans_first")
    assert "夜空中的星辰" in dual_src_first and r"\fad(120,120)" in dual_src_first
    # Extract Y coordinate of Chinese translation line vs Japanese main line
    import re
    def _pos_y_for(script: str, needle: str) -> float:
        for line in script.splitlines():
            if line.startswith("Dialogue:") and needle in line:
                m_pos = re.search(r"\\pos\(([0-9.]+),([0-9.]+)\)", line)
                assert m_pos is not None, f"Missing \\pos on {line}"
                return float(m_pos.group(2))
        raise AssertionError(f"Needle {needle!r} not found")

    assert _pos_y_for(dual_src_first, "夜空中的星辰") > _pos_y_for(dual_src_first, "星")
    assert _pos_y_for(dual_tr_first, "夜空中的星辰") < _pos_y_for(dual_tr_first, "星")

    # Astra High #4: Editing lyric text without regenerating karaoke must export NEW text, never stale syllables
    p_edit = Project()
    p_edit.translations = [Translation("t1", "旧词内容"), Translation("t2", "后半句新词")]
    r1 = Mapping("r1", ["t1"], start=1.0, end=3.0, confirmed=True)
    r1.karaoke_units = karaoke.build_even_karaoke_units("旧词内容", 1.0, 3.0)
    r2 = Mapping("r2", ["t2"], start=3.2, end=5.0, confirmed=True)  # No karaoke_units on r2
    p_edit.mappings = [r1, r2]
    p_edit.settings["karaoke_export_mode"] = "inline_kf"

    # Merge r1 (has karaoke) + r2 (no karaoke): sibling synthesis keeps BOTH halves!
    merged_row = editing.merge_mappings(p_edit, ["r1", "r2"])
    merged_id = merged_row.id if hasattr(merged_row, "id") else p_edit.mappings[0].id
    merged_row = next(m for m in p_edit.mappings if m.id == merged_id)
    ass_merged = export.render_project_ass(p_edit, content_mode="main")
    assert "旧词内容" in "".join(u["text"] for u in merged_row.karaoke_units if u["kind"] == "lyric")
    assert "后半句新词" in "".join(u["text"] for u in merged_row.karaoke_units if u["kind"] == "lyric")
    assert r"{\kf36}后{\kf36}半{\kf36}句{\kf36}新{\kf36}词" in ass_merged

    # Now edit text directly so karaoke_units become stale relative to surface text
    editing.Editor(p_edit, editing.History()).set_text(merged_id, "完全修改后的崭新歌词全文")
    ass_after_edit = export.render_project_ass(p_edit, content_mode="main")
    assert "完全修改后的崭新歌词全文" in ass_after_edit
    assert "旧词内容" not in ass_after_edit

    # Audit Old High #4: Whitespace-only edit ("away" -> "a way") preserves space in ASS just like SRT!
    p_ws = Project()
    p_ws.translations = [Translation("tw", "away")]
    mw = Mapping("mw", ["tw"], start=1.0, end=3.0, confirmed=True)
    mw.karaoke_units = karaoke.build_even_karaoke_units("away", 1.0, 3.0, language="english")
    p_ws.mappings = [mw]
    p_ws.settings["karaoke_export_mode"] = "inline_kf"
    editing.Editor(p_ws, editing.History()).set_text("mw", "a way")
    ass_ws = export.render_project_ass(p_ws, content_mode="main")
    import re as _re
    dlg_ws = [ln for ln in ass_ws.splitlines() if ln.startswith("Dialogue:")][-1]
    stripped_ws = _re.sub(r"\{[^}]*\}", "", dlg_ws.split(",", 9)[-1])
    assert stripped_ws == "a way"

    # Carbon P0-1: Monolingual project with simultaneous_lines=2 routes through render_project_ass in export_project
    p_mono = Project()
    p_mono.video = {"width": 1920, "height": 1080, "duration": 10.0}
    p_mono.translations = [Translation("a", "第一句单语KTV"), Translation("b", "第二句单语KTV")]
    p_mono.mappings = [
        Mapping("ma", ["a"], start=2.0, end=4.0, confirmed=True),
        Mapping("mb", ["b"], start=4.2, end=6.5, confirmed=True),
    ]
    p_mono.settings["simultaneous_lines"] = 2
    p_mono.settings["karaoke_lead_in_seconds"] = 1.5
    out_ass = tmp_path / "mono_ktv.ass"
    export.export_project(p_mono, str(out_ass), draft=True)
    mono_text = out_ass.read_text(encoding="utf-8-sig")
    # 2-line KTV slot positioning & lead-in pre-display (2.0 - 1.5 = 0.50s -> 0:00:00.50)
    assert "0:00:00.50" in mono_text
    assert r"\pos(" in mono_text

    # Carbon P1-1 & P1-2: Pinyin/Jyutping/Romaji/iteration ruby + sequential tap push-forward
    units = karaoke.build_even_karaoke_units("星街すい", 0.0, 4.0)
    units = karaoke.update_unit_ruby(units, 0, "xīng")
    units = karaoke.update_unit_ruby(units, 1, "sing1")
    units = karaoke.update_unit_ruby(units, 2, "suゝ")
    assert [u["ruby"] for u in units[:3]] == ["xīng", "sing1", "suゝ"]
    with pytest.raises(ValueError):
        karaoke.update_unit_ruby(units, 0, "汉字禁止作注音")
    with pytest.raises(ValueError):
        karaoke.update_unit_ruby(units, 0, r"{\pos(1,2)}")

    # Tap boundary #0 late at 2.8s (past original boundary #1 at 2.0s and #2 at 3.0s -> pushes right units proportionally!)
    tapped = karaoke.tap_karaoke_boundary(units, 0, 2.8)
    assert abs(tapped[0]["end"] - 2.8) < 1e-3
    assert tapped[0]["origin"] == "manual"
    assert tapped[1]["start"] < tapped[1]["end"] < tapped[2]["end"] < tapped[3]["end"] == 4.0


# ---------------------------------------------------------------------------
# 3. Astra State / Recovery / Museum / Legacy Backup / OCR Stretch Defenses
# ---------------------------------------------------------------------------
def test_v072_astra_recovery_isolation_pipeline_guard_legacy_bak_and_ocr_stretch(qt_app, tmp_path):
    # Static #1: document_id sanitization & confined storage path
    evil_id = "../../outside/..\\doc:bad*name"
    key = safe_document_file_key(evil_id)
    assert "/" not in key and "\\" not in key and ".." not in key
    rec_path = recovery_file_path(tmp_path / "store", evil_id)
    assert rec_path.parent.resolve() == (tmp_path / "store").resolve()
    with pytest.raises(ValueError):
        confined_storage_file(tmp_path / "store", "../escape.json")

    # High #2: Two Bridge windows on the same project document.id isolate recovery files
    proj_file = tmp_path / "shared.lyria"
    doc_init = ProjectDocument(entry_mode="edit")
    doc_init.project.translations = [Translation("t0", "初始文本")]
    doc_init.project.mappings = [Mapping("m0", ["t0"], start=0.5, end=2.0)]
    write_document(doc_init.snapshot(), proj_file)

    storage = tmp_path / "app_storage"
    b1 = Bridge(storage_dir=storage)
    b2 = Bridge(storage_dir=storage)
    try:
        assert b1.command("project.open", {"path": str(proj_file)})
        assert b2.command("project.open", {"path": str(proj_file)})
        for _ in range(60):
            if b1.document.id == doc_init.id and b2.document.id == doc_init.id:
                break
            delay(25)
        assert b1.document.id == doc_init.id == b2.document.id

        assert b1.command("row.edit", {"id": "m0", "text": "窗口甲未保存修改"})
        b1._save(False)
        for _ in range(40):
            if not b1._save_running:
                break
            delay(25)

        assert b2.command("row.edit", {"id": "m0", "text": "窗口乙第一次修改"})
        b2._save(False)
        for _ in range(40):
            if not b2._save_running:
                break
            delay(25)
        assert b2.command("row.edit", {"id": "m0", "text": "窗口乙第二次修改"})
        b2._save(False)
        for _ in range(40):
            if not b2._save_running:
                break
            delay(25)

        rec1 = Path(b1._resolve_recovery_target(b1.document.id))
        rec2 = Path(b2._resolve_recovery_target(b2.document.id))
        assert rec1 != rec2
        assert rec1.is_file() and rec2.is_file()
        d1 = load_document(rec1, recover=True)
        d2 = load_document(rec2, recover=True)
        assert editing.mapping_text(d1.project, d1.project.mappings[0]) == "窗口甲未保存修改"
        assert editing.mapping_text(d2.project, d2.project.mappings[0]) == "窗口乙第二次修改"

        # Audit High #1 (queued explicit save + late edit before project.open):
        # Must NOT lose late edits while an explicit save is in flight!
        import sys as _sys
        import threading as _threading
        proj_a = tmp_path / "proj_a_save_race.lyria"
        proj_b = tmp_path / "proj_b_save_race.lyria"
        assert b1.command("project.save", {"path": str(proj_a)})
        for _ in range(40):
            if not b1._save_running:
                break
            delay(25)
        b1.document.exported_revision = b1.document.revision
        write_document(ProjectDocument(entry_mode="edit").snapshot(explicit_save=True), proj_b)

        orig_write = write_document
        gate = _threading.Event()
        orig_mod = _sys.modules["desktop_qt.controller"]
        saved_fn = orig_mod.write_document
        def slow_write(*args, **kwargs):
            gate.wait(timeout=3.0)
            return saved_fn(*args, **kwargs)
        orig_mod.write_document = slow_write
        try:
            assert b1.command("project.save", {"path": str(proj_a)})
            assert b1.command("project.open", {"path": str(proj_b)})
            assert b1.command("row.edit", {"id": "m0", "text": "A-late等待期间刚改词"})
            gate.set()
            for _ in range(60):
                if not b1._save_running and not (b1.state.get("task") or {}).get("running"):
                    break
                delay(25)
            # Late edit MUST be preserved on Project A and switch must require close confirmation!
            assert editing.mapping_text(b1.document.project, b1.document.project.mappings[0]) == "A-late等待期间刚改词"
            assert b1.state["closeDialog"].get("visible") is True
            assert b1.command("close.resolve", {"choice": "cancel"})
        finally:
            gate.set()
            orig_mod.write_document = saved_fn

        # High #1: Pipeline recovery async completion must NOT overwrite edits made during load
        from lyricsync.storage import save_project
        pipe_file = tmp_path / "snap.pipeline.lyricsync.json"
        save_project(doc_init.project, pipe_file)
        assert b1.command("project.save", {"path": str(proj_file)})
        for _ in range(40):
            if not b1._save_running:
                break
            delay(25)
        b1.document.exported_revision = b1.document.revision
        # Kick off async pipeline recovery, then immediately edit row BEFORE worker callback runs on Qt event loop
        b1.command("project.recover", {"path": str(pipe_file)})
        assert b1.command("row.edit", {"id": "m0", "text": "读取备份期间刚刚输入的新词"})
        for _ in range(40):
            if not (b1.state.get("task") or {}).get("running"):
                break
            delay(25)
        assert editing.mapping_text(b1.document.project, b1.document.project.mappings[0]) == "读取备份期间刚刚输入的新词"

        # Astra High #5 & Med #5: "补全未生成句" skips existing tracks; locked row blocks B-key tap
        b1.document.project.translations.append(Translation("t1", "第二句空白"))
        b1.document.project.mappings.append(Mapping("m1", ["t1"], start=2.5, end=4.5))
        b1.selected = "m0"
        b1._changed()
        assert b1.command("karaoke.generate", {"scope": "selected", "force": True})
        assert b1.command("karaoke.moveBoundary", {"cueId": "m0", "boundaryIndex": 0, "timeSeconds": 0.66})
        custom_end = b1._row("m0").karaoke_units[0]["end"]
        assert abs(custom_end - 0.66) < 1e-3

        # "补全未生成句" populates m1 ONLY and keeps m0's 0.66s boundary intact!
        assert b1.command("karaoke.generate", {"scope": "all", "preserveMeasured": True})
        assert abs(b1._row("m0").karaoke_units[0]["end"] - 0.66) < 1e-3
        assert len(b1._row("m1").karaoke_units) > 0

        # Lock m0 -> B-key / tapNextBoundary must be rejected
        assert b1.command("row.lock", {"id": "m0", "locked": True})
        assert not b1.command("karaoke.tapNextBoundary", {"cueId": "m0", "timeSeconds": 1.2})
        assert abs(b1._row("m0").karaoke_units[0]["end"] - 0.66) < 1e-3
    finally:
        b1.shutdown()
        b2.shutdown()
        b1.wait_for_shutdown(qt_app)
        b2.wait_for_shutdown(qt_app)

    # Med #2: Legacy format v3 first in-place save preserves .v3.bak raw bytes
    legacy_path = tmp_path / "old_v3.lyria"
    v3_payload = json.loads(proj_file.read_text(encoding="utf-8"))
    v3_payload["format_version"] = 3
    raw_v3 = (json.dumps(v3_payload, ensure_ascii=False) + "\n").encode("utf-8")
    legacy_path.write_bytes(raw_v3)
    loaded_legacy = load_document(legacy_path)
    write_document(loaded_legacy.snapshot(explicit_save=True), legacy_path)
    v3_bak = tmp_path / "old_v3.lyria.v3.bak"
    assert v3_bak.is_file() and v3_bak.read_bytes() == raw_v3

    # Med #4: OCR timing candidate onto non-overlapping interval with karaoke_policy="stretch" preserves all syllables
    doc_ocr = ProjectDocument(entry_mode="ocr")
    p_ocr = doc_ocr.project
    p_ocr.translations = [Translation("tc", "星空记忆")]
    mc = Mapping("mc", ["tc"], start=1.0, end=3.0)
    mc.karaoke_units = karaoke.build_even_karaoke_units("星空记忆", 1.0, 3.0)
    p_ocr.mappings = [mc]
    snap = capture_source(doc_ocr, "ocr")
    gen_proj = Project.from_dict(p_ocr.to_dict())
    gen_proj.mappings[0].start = 5.0
    gen_proj.mappings[0].end = 7.0
    gen_proj.mappings[0].karaoke_units = []
    rec = candidate_from_project(snap, gen_proj)
    install_candidate(doc_ocr, rec)
    plan = prepare_apply(doc_ocr, rec["id"], [rec["rows"][0]["id"]], apply_text=False)
    assert plan["entries"][0]["karaoke_lost_syllables"] == 4
    hist = editing.History()
    apply_plan(doc_ocr, hist, plan, karaoke_policy="stretch")
    assert len(doc_ocr.project.mappings[0].karaoke_units) == 4
    assert abs(doc_ocr.project.mappings[0].karaoke_units[0]["start"] - 5.0) < 1e-3
    assert abs(doc_ocr.project.mappings[0].karaoke_units[-1]["end"] - 7.0) < 1e-3

    # Audit Old Med #4: Single-unit trim cutting off a mora/reading warns user via karaoke_lost_morae / karaoke_ruby_changed
    doc_mora = ProjectDocument(entry_mode="ocr")
    pm = doc_mora.project
    pm.translations = [Translation("tm", "星")]
    mm = Mapping("mm", ["tm"], start=1.0, end=3.0)
    mm.karaoke_units = [
        karaoke._unit(
            "星", 1.0, 3.0, 0, 1, "sudachi_even",
            ruby="ほし",
            morae=[{"kana": "ほ", "start": 1.0, "end": 2.0}, {"kana": "し", "start": 2.0, "end": 3.0}],
        )
    ]
    pm.mappings = [mm]
    snap_m = capture_source(doc_mora, "ocr")
    gen_m = Project.from_dict(pm.to_dict())
    gen_m.mappings[0].start = 2.1
    gen_m.mappings[0].end = 3.0
    gen_m.mappings[0].karaoke_units = []
    rec_m = candidate_from_project(snap_m, gen_m)
    install_candidate(doc_mora, rec_m)
    plan_m = prepare_apply(doc_mora, rec_m["id"], [rec_m["rows"][0]["id"]], apply_text=False)
    assert plan_m["entries"][0]["karaoke_lost_syllables"] == 0
    assert plan_m["entries"][0]["karaoke_lost_morae"] == 1
    assert plan_m["entries"][0]["karaoke_ruby_changed"] is True

    # Audit Cross-instance ui-preferences merge & shortcut conflict auto-reconcile
    from desktop_qt.shortcut_registry import ACTION_DEFINITIONS, reconcile_override_conflicts, resolve_shortcuts, update_ui_preferences
    assert all("大跳步" not in row[2] for row in ACTION_DEFINITIONS)
    prefs_dir = tmp_path / "cross_instance_prefs"
    update_ui_preferences(prefs_dir, {"shortcutOverrides": {"karaokeTap": "F8"}})
    merged_after_quality = update_ui_preferences(prefs_dir, {"previewQuality": "540p"})
    assert merged_after_quality["previewQuality"] == "540p"
    assert merged_after_quality["shortcutOverrides"]["karaokeTap"] == "F8"
    assert resolve_shortcuts(merged_after_quality)["bindings"]["auditionLine"] == "Shift+Space"

    reconciled, rec_notes = reconcile_override_conflicts({
        "shortcutBasePreset": "ae_pr",
        "shortcutConflicts": {"qwedrKeys": "aegisub"},
        "shortcutOverrides": {"addMarker": "Q"},
    })
    assert reconciled["shortcutOverrides"] == {}
    assert rec_notes and resolve_shortcuts(reconciled)["bindings"]["auditionBeforeIn"] == "Q"
    assert resolve_shortcuts(reconciled)["bindings"]["addMarker"] == "M"

    # High #6 (Python): Museum archive detection & split_environment read-only protection
    fake_museum = tmp_path / "FakeMuseum"
    (fake_museum / "package" / "app").mkdir(parents=True)
    (fake_museum / "LYRIA_MUSEUM_ARCHIVE.json").write_text("{}", encoding="utf-8")
    assert is_museum_archive(fake_museum / "package" / "app")
    assert _within_museum_tree(fake_museum / "package" / "state", fake_museum / "package")
    redirected = profiles_root(fake_museum / "package")
    assert redirected is not None and not str(redirected).startswith(str(fake_museum))
    assert not (fake_museum / "package" / "state").exists()


# ---------------------------------------------------------------------------
# 4. Dirty-Rect Libass Bit-Exactness (U5) & Rate-Aware Playback Clock (U6)
# ---------------------------------------------------------------------------
def test_v072_libass_dirty_rect_bit_exact_and_variable_speed_clock():
    renderer = LibassRenderer(width=1920, height=1080)
    script = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Microsoft YaHei,64,&H00FFFFFF,&H000088FF,&H00201028,&H64000000,-1,0,0,0,100,100,0,0,1,3,0,2,30,30,48,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:05.00,Default,,0,0,0,,{\\kf120}低{\\kf120}配{\\kf120}流{\\kf140}畅
"""
    renderer.set_script(script)
    frame1 = renderer.render(1500)
    buf_id_1 = id(renderer._canvas_u8)
    box1 = frame1.dirty_box
    rgba1 = frame1.rgba
    assert rgba1.shape == (1080, 1920, 4) and rgba1.dtype == np.uint8
    assert box1 is not None
    x0, y0, x1, y1 = box1
    # Dirty box covers only the tight subtitle region (< 25% of 1920x1080 pixels!)
    assert (x1 - x0) * (y1 - y0) < 1920 * 1080 * 0.25
    assert int(rgba1[y0:y1, x0:x1, 3].max()) > 200
    assert int(rgba1[:y0, :, 3].max()) == 0

    # Empty timestamp clears previous dirty box cleanly while reusing exact same _canvas_u8 allocation
    frame_empty = renderer.render(8000)
    assert id(renderer._canvas_u8) == buf_id_1
    assert int(frame_empty.rgba[:, :, 3].max()) == 0

    # Variable playback rate AudioPositionClock math (0.5x half speed & 2.0x double speed)
    clk = AudioPositionClock(max_prediction=0.08)
    assert clk.sample(1.00, now=10.00, running=True, rate=0.5) == pytest.approx(1.00)
    assert clk.sample(1.02, now=10.04, running=True, rate=0.5) == pytest.approx(1.02)
    # 40ms wall elapsed at 0.5x -> +20ms audio advance (1.04s), NOT +40ms!
    assert clk.sample(1.02, now=10.08, running=True, rate=0.5) == pytest.approx(1.04)

    clk2 = AudioPositionClock(max_prediction=0.08)
    clk2.sample(2.00, now=20.00, running=True, rate=2.0)
    clk2.sample(2.08, now=20.04, running=True, rate=2.0)
    # 30ms wall elapsed at 2.0x -> +60ms audio advance (2.14s)
    assert clk2.sample(2.08, now=20.07, running=True, rate=2.0) == pytest.approx(2.14)


# ---------------------------------------------------------------------------
# 5. Live QML End-to-End Test: Detached Window, Shortcut Center, Guarded B-Key,
#    Inline Timeline Karaoke Bar, 1280px Header, CommandPalette & Speed Controls
# ---------------------------------------------------------------------------
def test_v072_qml_detached_video_shortcuts_karaoke_speed_and_palette(qt_app, tmp_path):
    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda items: warnings.extend(str(w.toString()) for w in items))
    bridge = Bridge(storage_dir=tmp_path / "qml_v072_full")
    try:
        assert bridge.command("media.open", {"path": str(ROOT / "examples/synthetic_mv.mp4")})
        for _ in range(100):
            if bridge.media.get("ready"):
                break
            delay(40)
        p = bridge.document.project
        p.translations = [
            Translation("t0", "すいせい星空"),
            Translation("t1", "第二句测试歌词"),
        ]
        p.mappings = [
            Mapping("m0", ["t0"], start=0.2, end=2.2, confirmed=True),
            Mapping("m1", ["t1"], start=2.4, end=4.0, confirmed=True),
        ]
        bridge.selected = "m0"
        bridge._startup_visible = False
        bridge.stage = "review"
        bridge._changed()

        # Carbon P1-2: graphemeSplitOffsets splits multi-char syllable at every interior gap
        splits = bridge.graphemeSplitOffsets("すいせい")
        assert [s["offset"] for s in splits] == [1, 2, 3]
        assert splits[1]["label"] == "すい | せい"

        engine.rootContext().setContextProperty("bridge", bridge)
        engine.load(QUrl.fromLocalFile(str(QML_ROOT / "Main.qml")))
        assert engine.rootObjects(), "Main.qml failed to load"
        win = engine.rootObjects()[0]
        win.resize(1280, 860)
        win.show()
        delay(160)

        # Carbon P2-4: ActionButton rollTextOnChange defaults to False
        del_btn = _find(win, "fullDeleteBtn")
        assert del_btn is not None and del_btn.property("rollTextOnChange") is False

        # U1: shortcutsDialog opens without height collapse
        sc_dlg = _find(win, "shortcutsDialog")
        sc_body = _find(win, "shortcutsBodyCard")
        assert sc_dlg is not None and sc_body is not None
        QMetaObject.invokeMethod(sc_dlg, "open")
        delay(80)
        assert float(sc_body.height()) >= 240.0
        assert float(sc_dlg.property("implicitHeight")) >= float(sc_body.height()) + 70.0
        QMetaObject.invokeMethod(sc_dlg, "close")
        delay(40)

        # U2: AE+PR vs Aegisub conflict switch & custom keycap override + persistence
        assert bridge.state["shortcuts"]["bindings"]["ctrlArrowLeft"] == "Ctrl+Left"
        assert bridge.state["shortcuts"]["bindings"]["auditionBeforeIn"] == ""
        assert bridge.command("shortcuts.setConflict", {"group": "ctrlArrows", "side": "aegisub"})
        assert bridge.command("shortcuts.setConflict", {"group": "qwedrKeys", "side": "aegisub"})
        delay(30)
        assert bridge.state["shortcuts"]["bindings"]["ctrlArrowLeft"] == ""
        assert bridge.state["shortcuts"]["bindings"]["jumpPrevBoundary"] == "Ctrl+Left"
        assert bridge.state["shortcuts"]["bindings"]["auditionBeforeIn"] == "Q"

        assert bridge.command("shortcuts.setOverride", {"action": "karaokeTap", "sequence": "F8"})
        assert bridge.state["shortcuts"]["bindings"]["karaokeTap"] == "F8"
        saved_prefs = load_ui_preferences(tmp_path / "qml_v072_full")
        assert saved_prefs["shortcutConflicts"]["ctrlArrows"] == "aegisub"
        assert saved_prefs["shortcutOverrides"]["karaokeTap"] == "F8"
        assert len(find_binding_conflicts(saved_prefs, "addMarker", "F8")) == 1
        assert bridge.command("shortcuts.resetAll", {})
        assert bridge.state["shortcuts"]["bindings"]["karaokeTap"] == "B"

        # U5 & U6: Low-spec previewQuality & 0.25x..2.0x playback speed controls
        assert bridge.command("settings.set", {"key": "previewQuality", "value": "540p"})
        delay(30)
        overlay = _find(win, "assSubtitleOverlay")
        assert overlay is not None and int(overlay.property("renderHeight")) <= 540
        assert bridge.command("settings.set", {"key": "previewQuality", "value": "auto"})

        assert bridge.command("media.setRate", {"rate": 0.5})
        delay(20)
        assert bridge.media["playbackRate"] == pytest.approx(0.5)
        speed_btn = _find(win, "previewPlaybackSpeedBtn")
        assert speed_btn is not None and speed_btn.property("text") == "0.5x"
        # Audit Med #1: stepRate respects negative delta (Alt+- slows down instead of speeding up!)
        assert bridge.command("media.resetRate", {})
        assert bridge.media["playbackRate"] == pytest.approx(1.0)
        assert bridge.command("media.stepRate", {"delta": -1})
        assert bridge.media["playbackRate"] == pytest.approx(0.75)
        assert bridge.command("media.stepRate", {"delta": 1})
        assert bridge.media["playbackRate"] == pytest.approx(1.0)
        assert bridge.command("media.resetRate", {})
        assert bridge.media["playbackRate"] == pytest.approx(1.0)

        # U3 & Live UI Polish: previewDetachVideoBtn sits to the LEFT of previewDragScopePill;
        # Detachable Floating Video Window brings the full unified playerControls with it (hiding compactPlayer in Main.qml)
        detach_btn = _find(win, "previewDetachVideoBtn")
        scope_pill = _find(win, "previewDragScopePill")
        assert detach_btn is not None and scope_pill is not None
        assert float(detach_btn.x()) < float(scope_pill.x())

        detached_win = _find(win, "detachedVideoWin")
        main_preview = _find(win, "mainPreviewPanel")
        compact_player = _find(win, "audioOnlyPlayback")
        header_dock_btn = _find(win, "headerDockVideoBackBtn")
        assert detached_win is not None and main_preview is not None and compact_player is not None
        assert main_preview.isVisible() is True
        assert detached_win.isVisible() is False

        assert bridge.command("view.setVideoDetached", {"detached": True})
        delay(80)
        assert detached_win.isVisible() is True
        assert main_preview.isVisible() is False
        assert compact_player.isVisible() is False  # No leftover duplicate playback controls in Main.qml!
        assert header_dock_btn is not None and header_dock_btn.isVisible() is True
        for det_name in (
            "detachedTitlebarStrip",
            "detachedZoomPill",
            "detachedTitlebarCaption",
            "detachedPlayerControls",
            "detachedTransportPreviousCue",
            "detachedPlayPauseBtn",
            "detachedTransportNextCue",
            "detachedPlayCueBtn",
            "detachedMuteBtn",
            "detachedAddMarkerBtn",
            "detachedSpeedBtn",
            "detachedMoreToolsBtn",
            "detachedSubtitleStyleBtn",
            "detachedSeekRail",
        ):
            assert _find(detached_win, det_name) is not None, det_name

        # Switch to Full-Width while detached -> fullPreviewStage stays collapsed so AssFxStudio fills width!
        win.setProperty("fullWidthReview", True)
        delay(80)
        full_stage = _find(win, "fullPreviewStage")
        full_dock_btn = _find(win, "fullDockVideoBackBtn")
        assert full_stage is not None and full_stage.isVisible() is False
        assert full_dock_btn is not None and full_dock_btn.isVisible() is True

        # Dock back -> restores inline preview and confirms fullStagePopoutBtn is to the LEFT of fullStageDragScopePill!
        assert bridge.command("view.setVideoDetached", {"detached": False})
        delay(80)
        assert detached_win.isVisible() is False
        assert full_stage.isVisible() is True
        full_stage.setProperty("gizmoMode", "none")
        delay(40)
        full_pop_btn = _find(win, "fullStagePopoutBtn")
        full_scope_pill = _find(win, "fullStageDragScopePill")
        assert full_pop_btn is not None and full_scope_pill is not None and full_scope_pill.isVisible() is True
        assert float(full_pop_btn.x()) < float(full_scope_pill.x())
        win.setProperty("fullWidthReview", False)
        delay(80)
        assert main_preview.isVisible() is True

        # SettingsPage Live UI Polish: right-aligned closeSettingsButton, mouse wheel scrolling,
        # and persistent conflict row delegates + spring-gliding backdrop!
        win.setProperty("workspace", "settings")
        delay(120)
        settings_flick = _find(win, "settingsFlickable")
        close_settings_btn = _find(win, "closeSettingsButton")
        assert settings_flick is not None and close_settings_btn is not None
        assert float(settings_flick.property("contentHeight")) > float(settings_flick.height()) + 200.0
        assert float(close_settings_btn.x()) > 680.0  # Right-aligned at 920px header edge, never stuck in the middle!

        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QPointingDevice, QWheelEvent
        # Simulate Windows 11 high-resolution smooth mouse wheel (-15 ticks with ScrollUpdate phase)
        ts = 5000
        for _ in range(16):
            ts += 8
            wheel_pt = settings_flick.mapToScene(QPointF(settings_flick.width() * 0.5, settings_flick.height() * 0.5))
            wheel_ev = QWheelEvent(
                wheel_pt,
                win.mapToGlobal(wheel_pt.toPoint()),
                QPoint(0, 0),
                QPoint(0, -15),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.ScrollUpdate,
                False,
                Qt.MouseEventSource.MouseEventNotSynthesized,
                QPointingDevice.primaryPointingDevice(),
            )
            wheel_ev.setTimestamp(ts)
            qt_app.sendEvent(win, wheel_ev)
            delay(8)
        delay(220)
        assert float(settings_flick.property("contentY")) >= 180.0  # SmoothWheelScroll glides properly!

        # Inactive other-school slots hidden by default ("未绑定" noise cleanup), toggleable via button
        toggle_inactive = _find(win, "toggleInactiveShortcutsBtn")
        assert toggle_inactive is not None and toggle_inactive.isVisible() is True
        assert _find(win, "shortcutRecordBtn_auditionBeforeIn") is None  # AE+PR default hides Aegisub-only slots
        _click_item(win, toggle_inactive)
        delay(50)
        assert _find(win, "shortcutRecordBtn_auditionBeforeIn") is not None
        _click_item(win, toggle_inactive)
        delay(50)

        # Audit Recording Focus Guard: While recording a key in SettingsPage, pressing Ctrl+S does NOT save project!
        settings_page_item = _find(win, "settingsPage")
        assert settings_page_item is not None
        bridge.document.touch()
        bridge._changed()
        delay(30)
        assert bridge.state["project"]["dirty"] is True
        settings_page_item.setProperty("recordingActionId", "addMarker")
        delay(40)
        QTest.keyClick(win, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
        delay(60)
        assert bridge.state["project"]["dirty"] is True  # Must NOT have triggered saveProject!
        conflict_dlg = _find(win, "shortcutConflictDialog")
        if conflict_dlg is not None and conflict_dlg.property("visible"):
            QMetaObject.invokeMethod(conflict_dlg, "close")
        settings_page_item.setProperty("recordingActionId", "")
        delay(30)

        sw_ctrl = _find(win, "conflictSwitch_ctrlArrows")
        bd_ctrl = _find(win, "conflictBackdrop_ctrlArrows")
        assert sw_ctrl is not None and bd_ctrl is not None
        assert sw_ctrl.property("sliderReady") is True
        x_ae_side = float(bd_ctrl.x())
        assert bridge.command("shortcuts.setConflict", {"group": "ctrlArrows", "side": "aegisub"})
        delay(320)
        assert _find(win, "conflictSwitch_ctrlArrows") == sw_ctrl  # Delegate kept alive so SpringAnimation runs!
        assert float(bd_ctrl.x()) > x_ae_side + 150.0  # Active backdrop glided from AE+PR card to Aegisub card!
        assert bridge.command("shortcuts.setConflict", {"group": "ctrlArrows", "side": "ae_pr"})
        delay(120)
        win.setProperty("workspace", "make")
        delay(80)

        # Carbon P1-5 & P1-3 & P0-3: At 1280px, timelineHeader stays single-row (29px),
        # entering karaokeMode disables manualTiming and reveals inlineKaraokeBar, and B key taps sequentially!
        tl_hdr = _find(win, "timelineHeader")
        assert tl_hdr is not None and abs(float(tl_hdr.height()) - 29.0) < 1.0
        assert bridge.command("timeline.manualMode", {"enabled": True})
        assert bridge.state["manualTiming"]["enabled"] is True

        k_seg = _find(win, "timelineKaraokeModePill_karaoke")
        assert k_seg is not None
        _click_item(win, k_seg)
        delay(60)
        assert bridge.state["manualTiming"]["enabled"] is False
        assert abs(float(tl_hdr.height()) - 29.0) < 1.0
        inline_bar = _find(win, "timelineInlineKaraokeBar")
        assert inline_bar is not None and inline_bar.isVisible() is True

        assert bridge.command("karaoke.generate", {"scope": "selected", "force": True})
        delay(40)
        assert bridge.state["karaokeTapIndex"] == 0
        assert bridge.command("media.seekSeconds", {"seconds": 0.75})
        delay(30)
        QTest.keyClick(win, Qt.Key.Key_B)
        delay(40)
        assert abs(bridge._row("m0").karaoke_units[0]["end"] - 0.75) < 0.05
        assert bridge.state["karaokeTapIndex"] == 1

        # Audit Med #3 & #6 (DetachedWindow dynamic shortcuts, no auto-repeat, & basic subtitle fallback without libass):
        assert bridge.command("shortcuts.setOverride", {"action": "karaokeTap", "sequence": "F8"})
        assert bridge.command("settings.set", {"key": "libassPreview", "value": False})
        assert bridge.command("view.setVideoDetached", {"detached": True})
        delay(100)
        assert detached_win.isVisible() is True
        # Basic fallback subtitle visible when libass is off
        fb_label = _find(detached_win, "detachedSubtitleFallback")
        fb_row0 = _find(detached_win, "detachedSubtitleRow_0")
        assert (fb_label is not None and fb_label.isVisible()) or (fb_row0 is not None and fb_row0.isVisible())

        # Old B in detached window does NOT tap when rebound to F8; F8 taps once; autoRepeat F8 is blocked!
        tap_idx_before = bridge.state["karaokeTapIndex"]
        QTest.keyClick(detached_win, Qt.Key.Key_B)
        delay(30)
        assert bridge.state["karaokeTapIndex"] == tap_idx_before

        assert bridge.command("media.seekSeconds", {"seconds": 1.05})
        delay(20)
        QTest.keyClick(detached_win, Qt.Key.Key_F8)
        delay(40)
        assert bridge.state["karaokeTapIndex"] == (tap_idx_before + 1 if tap_idx_before < len(bridge._row("m0").karaoke_units) - 2 else 0)
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent
        after_f8_end = bridge._row("m0").karaoke_units[tap_idx_before]["end"]
        assert abs(after_f8_end - 1.05) < 0.05
        # Send autoRepeat F8 event to detached window -> must NOT advance!
        tap_after_one = bridge.state["karaokeTapIndex"]
        qt_app.sendEvent(detached_win, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F8, Qt.KeyboardModifier.NoModifier, "", True, 1))
        qt_app.sendEvent(detached_win, QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_F8, Qt.KeyboardModifier.NoModifier, "", True, 1))
        delay(30)
        assert bridge.state["karaokeTapIndex"] == tap_after_one

        # Audit Med #7: Zero-coordinate \pos(0,0) single-cue drag starts from 0, never jumping to 960/920!
        assert bridge.command("view.setDragScope", {"scope": "single"})
        assert bridge.command("ass.setCueFx", {"ids": ["m0"], "prefixTags": r"{\pos(0,0)\an7}"})
        delay(180)
        assert bridge.command("media.seekSeconds", {"seconds": 1.0})
        delay(50)
        box0 = next((b for b in (bridge.media.get("interactiveCueBoxes") or []) if b.get("cueId") == "m0"), None)
        assert box0 is not None
        assert box0.get("anchorX") == pytest.approx(0.0)
        assert box0.get("anchorY") == pytest.approx(0.0)
        stage_box = _find(detached_win, "detachedStageBox")
        drag_area = _find(detached_win, "detachedCueDragArea")
        assert stage_box is not None and drag_area is not None
        start_pt = stage_box.mapToScene(QPointF(4.0, 4.0)).toPoint()
        end_pt = stage_box.mapToScene(QPointF(18.0, 4.0)).toPoint()
        QTest.mousePress(detached_win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start_pt)
        QTest.mouseMove(detached_win, end_pt, 20)
        QTest.mouseRelease(detached_win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end_pt)
        delay(60)
        fx_m0 = (bridge.document.project.settings.get("cue_ass_effects") or {}).get("m0", {}).get("prefix_tags", "")
        import re as _re_pos
        m_xy = _re_pos.search(r"\\pos\(([-0-9.]+),([-0-9.]+)\)", fx_m0)
        assert m_xy is not None
        assert 5.0 <= float(m_xy.group(1)) <= 60.0 and abs(float(m_xy.group(2))) < 5.0

        assert bridge.command("view.setDragScope", {"scope": "global"})
        assert bridge.command("view.setVideoDetached", {"detached": False})
        assert bridge.command("settings.set", {"key": "libassPreview", "value": True})
        assert bridge.command("shortcuts.resetAll", {})
        delay(40)

        # Guard check (Carbon P0-3): When CommandPalette input has textFocus, pressing B must NOT mutate karaoke!
        cmd_pal = _find(win, "commandPalette")
        QMetaObject.invokeMethod(cmd_pal, "openPalette")
        delay(80)
        before_b = bridge._row("m0").karaoke_units[1]["end"]
        QTest.keyClick(win, Qt.Key.Key_B)
        delay(30)
        assert bridge._row("m0").karaoke_units[1]["end"] == before_b

        # Carbon P2-3: CommandPalette Pinyin initials ("dc") & English ("detach") search + startup filtering
        cmd_pal.setProperty("query", "dc")
        delay(20)
        dc_hits = cmd_pal.property("filteredItems")
        dc_list = dc_hits.toVariant() if hasattr(dc_hits, "toVariant") else list(dc_hits)
        assert any(it["key"] == "stageExport" for it in dc_list)
        QMetaObject.invokeMethod(cmd_pal, "close")
        delay(30)

        bridge._startup_visible = True
        bridge._changed()
        delay(40)
        cmd_pal.setProperty("query", "")
        startup_items = cmd_pal.property("filteredItems")
        st_list = startup_items.toVariant() if hasattr(startup_items, "toVariant") else list(startup_items)
        st_keys = {it["key"] for it in st_list}
        assert "projectOpen" in st_keys and "modelCenter" in st_keys
        assert "toggleFullWidth" not in st_keys and "projectSave" not in st_keys

        assert not warnings, warnings
    finally:
        for obj in engine.rootObjects():
            obj.close()
        engine.clearComponentCache()
        del engine
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)


# ---------------------------------------------------------------------------
# 6. Compiled C# LyriaUpdater & SetupStub Security Tests (Astra High #6, Med #7/#8, Static #2)
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not CSC_EXE.is_file(), reason="Windows .NET Framework csc.exe not available")
def test_v072_compiled_csharp_updater_and_setup_security_defenses(tmp_path):
    bin_dir = tmp_path / "cs_bin"
    bin_dir.mkdir()
    icon = ROOT / "desktop_qt" / "assets" / "app" / "lyria.ico"
    manifest_xml = ROOT / "packaging" / "updater" / "app.manifest"
    safe_cs = ROOT / "packaging" / "updater" / "SafeFiles.cs"
    updater_cs = ROOT / "packaging" / "updater" / "LyriaUpdater.cs"
    setup_cs = ROOT / "packaging" / "media-security" / "setup" / "SetupStub.cs"

    updater_exe = bin_dir / "LyriaUpdater.exe"
    setup_stub = bin_dir / "SetupStub.exe"
    for out_exe, src_cs in ((updater_exe, updater_cs), (setup_stub, setup_cs)):
        res = subprocess.run(
            [
                str(CSC_EXE), "/nologo", "/optimize+", "/utf8output", "/target:winexe", "/platform:x64",
                "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll",
                "/r:System.Web.Extensions.dll",
                f"/win32icon:{icon}", f"/win32manifest:{manifest_xml}", f"/out:{out_exe}",
                str(safe_cs), str(src_cs),
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        assert res.returncode == 0, res.stdout + res.stderr

    # Build a minimal valid v0.7.2 update package (app.zip + manifest.json with 1 runtime file)
    pkg_dir = tmp_path / "pkg"
    pkg_dir.mkdir()
    app_bytes = b"NEW_APP_V072"
    rt_good_bytes = b"GOOD_RUNTIME_DLL_16B"
    app_zip = pkg_dir / "app.zip"
    with zipfile.ZipFile(app_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("app/Lyria.txt", app_bytes)
    manifest_doc = {
        "schema": 1,
        "version": "v0.7.2",
        "display_version": "v0.7.2 测试版",
        "entry_exe": "app/Lyria.exe",
        "packages": {
            "app": {"asset": "app.zip", "bytes": app_zip.stat().st_size, "sha256": hashlib.sha256(app_bytes).hexdigest()},
        },
        "files": [
            {"path": "app/Lyria.txt", "group": "app", "bytes": len(app_bytes), "sha256": hashlib.sha256(app_bytes).hexdigest()},
            {"path": "shared-runtime/core.dll", "group": "runtime", "bytes": len(rt_good_bytes), "sha256": hashlib.sha256(rt_good_bytes).hexdigest()},
        ],
    }
    # Fix app package sha256 to zip sha256
    manifest_doc["packages"]["app"]["sha256"] = hashlib.sha256(app_zip.read_bytes()).hexdigest()
    mf_path = pkg_dir / "manifest.json"
    mf_path.write_text(json.dumps(manifest_doc), encoding="utf-8")

    # 1. Astra High #6: Museum archive marker blocks LyriaUpdater in-place update
    museum_root = tmp_path / "MuseumArchive"
    (museum_root / "package" / "shared-runtime").mkdir(parents=True)
    (museum_root / "LYRIA_MUSEUM_ARCHIVE.json").write_text("{}", encoding="utf-8")
    (museum_root / "package" / "shared-runtime" / "core.dll").write_bytes(rt_good_bytes)
    r_museum = subprocess.run(
        [
            str(updater_exe), "--mode", "local", "--silent",
            "--install-root", str(museum_root / "package"),
            "--manifest", str(mf_path), "--app-zip", str(app_zip),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert r_museum.returncode != 0
    assert not (museum_root / "package" / "app" / "Lyria.txt").exists()

    # 2. Astra Med #7: Same-length corrupted runtime DLL on disk (even with matching old manifest.json!) is caught by real SHA-256!
    corrupt_install = tmp_path / "CorruptInstall"
    (corrupt_install / "shared-runtime").mkdir(parents=True)
    corrupt_bytes = b"BAD!_RUNTIME_DLL_16B"
    assert len(corrupt_bytes) == len(rt_good_bytes)
    (corrupt_install / "shared-runtime" / "core.dll").write_bytes(corrupt_bytes)
    (corrupt_install / "manifest.json").write_text(mf_path.read_text(encoding="utf-8"), encoding="utf-8")
    r_corrupt = subprocess.run(
        [
            str(updater_exe), "--mode", "local", "--silent",
            "--install-root", str(corrupt_install),
            "--manifest", str(mf_path), "--app-zip", str(app_zip),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert r_corrupt.returncode != 0

    # When runtime DLL has genuine matching SHA-256, local update succeeds cleanly!
    (corrupt_install / "shared-runtime" / "core.dll").write_bytes(rt_good_bytes)
    r_ok = subprocess.run(
        [
            str(updater_exe), "--mode", "local", "--silent",
            "--install-root", str(corrupt_install),
            "--manifest", str(mf_path), "--app-zip", str(app_zip),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert r_ok.returncode == 0, r_ok.stdout + r_ok.stderr
    assert (corrupt_install / "app" / "Lyria.txt").read_bytes() == app_bytes

    # 3. SetupStub stage-then-swap & junction ancestor rejection (Astra Med #8 & Static #2)
    payload_zip = pkg_dir / "setup_payload.zip"
    with zipfile.ZipFile(payload_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("app/Lyria.txt", app_bytes)
        zf.writestr("manifest.json", mf_path.read_bytes())
    stub_raw = setup_stub.read_bytes()
    pz_raw = payload_zip.read_bytes()
    mini_setup = bin_dir / "MiniSetup.exe"
    mini_setup.write_bytes(
        stub_raw
        + pz_raw
        + struct.pack("<16sQQ32s", b"LYRIA070SETUP\0\0\0", len(stub_raw), len(pz_raw), hashlib.sha256(pz_raw).digest())
    )

    real_target = tmp_path / "RealTarget"
    real_target.mkdir()
    junction_parent = tmp_path / "JunctionLink"
    mklink = subprocess.run(["cmd", "/c", "mklink", "/J", str(junction_parent), str(real_target)], capture_output=True)
    if mklink.returncode == 0:
        r_junc = subprocess.run(
            [str(mini_setup), "--silent", "--dir", str(junction_parent / "SubInstall")],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        assert r_junc.returncode != 0
        assert not (real_target / "SubInstall" / "app" / "Lyria.txt").exists()

    # Audit High #2 (SetupStub non-empty directory identity protection):
    # 1) Arbitrary non-empty directory without valid Lyria manifest/binary MUST be rejected & user files untouched!
    foreign_dir = tmp_path / "ForeignAppDir"
    foreign_dir.mkdir(parents=True)
    (foreign_dir / "user_keep.txt").write_text("USER_PERSONAL_DATA", encoding="utf-8")
    r_foreign = subprocess.run(
        [str(mini_setup), "--silent", "--dir", str(foreign_dir)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert r_foreign.returncode != 0
    assert (foreign_dir / "user_keep.txt").read_text(encoding="utf-8") == "USER_PERSONAL_DATA"
    assert not (foreign_dir / "app" / "Lyria.txt").exists()

    # 2) Forged unverified base-files.json without valid verified Lyria binary hash MUST ALSO be rejected!
    forged_dir = tmp_path / "ForgedManifestDir"
    forged_dir.mkdir(parents=True)
    (forged_dir / "user_keep.txt").write_text("FORGED_PROTECTED", encoding="utf-8")
    (forged_dir / "base-files.json").write_text(
        json.dumps({"version": "0.6.4", "files": [{"path": "user_keep.txt"}]}),
        encoding="utf-8",
    )
    r_forged = subprocess.run(
        [str(mini_setup), "--silent", "--dir", str(forged_dir)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert r_forged.returncode != 0
    assert (forged_dir / "user_keep.txt").read_text(encoding="utf-8") == "FORGED_PROTECTED"

    # 3) Verified v0.6.4 install (matching SHA-256 on v0.6.4/Lyria.exe & retired files) succeeds,
    #    prunes only verified retired files, and preserves unrelated user_keep.txt!
    clean_install = tmp_path / "CleanSetupTarget"
    (clean_install / "v0.6.4").mkdir(parents=True)
    (clean_install / "old_dir").mkdir(parents=True)
    old_exe_bytes = b"VERIFIED_OLD_064_LYRIA_EXE"
    old_ret_bytes = b"old_retired_dll"
    (clean_install / "v0.6.4" / "Lyria.exe").write_bytes(old_exe_bytes)
    (clean_install / "old_dir" / "retired.dll").write_bytes(old_ret_bytes)
    (clean_install / "base-files.json").write_text(
        json.dumps({
            "version": "0.6.4",
            "files": [
                {"path": "v0.6.4/Lyria.exe", "bytes": len(old_exe_bytes), "sha256": hashlib.sha256(old_exe_bytes).hexdigest()},
                {"path": "old_dir/retired.dll", "bytes": len(old_ret_bytes), "sha256": hashlib.sha256(old_ret_bytes).hexdigest()},
            ],
        }),
        encoding="utf-8",
    )
    (clean_install / "user_keep.txt").write_text("KEEP_ME", encoding="utf-8")
    r_setup_ok = subprocess.run(
        [str(mini_setup), "--silent", "--dir", str(clean_install)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert r_setup_ok.returncode == 0, r_setup_ok.stdout + r_setup_ok.stderr
    assert (clean_install / "app" / "Lyria.txt").read_bytes() == app_bytes
    assert (clean_install / "user_keep.txt").read_text(encoding="utf-8") == "KEEP_ME"
    assert not (clean_install / "old_dir").exists()
    assert not (clean_install / "base-files.json").exists()


# ---------------------------------------------------------------------------
# 7. Packaging Recipe Assets & Proxy-Free Resilient Downloader Tests (v0.7.2 Hotfix)
# ---------------------------------------------------------------------------
def test_v072_release_manifest_includes_nvidia_recipe_and_patched_liblzma(tmp_path):
    import importlib.util
    from tools import audit_portable_runtime as audit

    spec = importlib.util.spec_from_file_location("build_v072_release", ROOT / "packaging" / "build_v072_release.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)

    contract = audit.manifest()
    required = set(contract["required_resources"])
    assert builder.NVIDIA_RECIPE_REL in required
    assert builder.PATCHED_LIBLZMA_REL in required

    app_dir = tmp_path / "app"
    museum_v064 = tmp_path / "v064"
    museum_v064.mkdir()
    (app_dir / "Lyria.exe").parent.mkdir(parents=True, exist_ok=True)
    (app_dir / "Lyria.exe").write_bytes(b"exe")
    recipe = app_dir / "_internal" / "resources" / "nvidia-online-recipe.zip"
    recipe.parent.mkdir(parents=True, exist_ok=True)
    recipe.write_bytes(b"recipe-zip")
    lzma_dll = app_dir / "_internal" / "resources" / "windows-runtime" / "liblzma-5.dll"
    lzma_dll.parent.mkdir(parents=True, exist_ok=True)
    lzma_dll.write_bytes(b"lzma-dll")

    # Even if an identical copy existed in v0.6.4, both assets must go into app.zip!
    m_recipe = museum_v064 / "_internal" / "resources" / "nvidia-online-recipe.zip"
    m_recipe.parent.mkdir(parents=True, exist_ok=True)
    m_recipe.write_bytes(b"recipe-zip")
    m_lzma = museum_v064 / "_internal" / "resources" / "windows-runtime" / "liblzma-5.dll"
    m_lzma.parent.mkdir(parents=True, exist_ok=True)
    m_lzma.write_bytes(b"lzma-dll")

    app_zip = tmp_path / "app.zip"
    rt_zip = tmp_path / "runtime.zip"
    with zipfile.ZipFile(rt_zip, "w", zipfile.ZIP_DEFLATED) as rzf:
        app_entries, rt_entries = builder._package_app_and_static_runtime(app_dir, museum_v064, app_zip, rzf)
    app_paths = {e["path"] for e in app_entries}
    rt_paths = {e["path"] for e in rt_entries}
    assert "app/_internal/resources/nvidia-online-recipe.zip" in app_paths
    assert "app/_internal/resources/windows-runtime/liblzma-5.dll" in app_paths
    assert "app/_internal/resources/nvidia-online-recipe.zip" not in rt_paths
    assert "app/_internal/resources/windows-runtime/liblzma-5.dll" not in rt_paths


def test_v072_nvidia_amd_preflight_multi_mirror_range_resume_and_corrupt_cleanup(tmp_path, monkeypatch):
    import io
    import time
    from lyricsync import online_nvidia as nv
    from lyricsync import online_amd as amd
    from desktop_qt.local_model_tasks import ModelTasks
    from PySide6.QtWidgets import QApplication

    # 1. URL list verification: no 403 Tsinghua link, multi-mirror fallback for both torch and ort-gpu
    torch_urls = nv.wheel_urls("torch", "mirror")
    assert torch_urls[0].startswith("https://mirror.sjtu.edu.cn/")
    assert any(u.startswith("https://mirrors.aliyun.com/") for u in torch_urls)
    assert any(u.startswith("https://mirror.nju.edu.cn/") for u in torch_urls)
    ort_urls = nv.wheel_urls("onnxruntime-gpu", "mirror")
    assert not any("pypi.tuna.tsinghua.edu.cn" in u for u in ort_urls)
    assert any(u.startswith("https://mirrors.aliyun.com/") for u in ort_urls)
    assert any(u.startswith("https://mirrors.cloud.tencent.com/") for u in ort_urls)
    assert any(u.startswith("https://mirror.nju.edu.cn/") for u in ort_urls)

    # 2. Preflight rejects missing nvidia-online-recipe.zip BEFORE any download call
    base = tmp_path / "pkg"
    app = base / "app"
    (app / "_internal" / "resources").mkdir(parents=True)
    (base / "shared-runtime").mkdir(parents=True)
    (base / "shared-runtime" / "lyria-shared-runtime.json").write_text("{}", encoding="utf-8")
    fetch_calls = []
    monkeypatch.setattr(nv, "driver", lambda: {"cuda_driver_api": 12080, "devices": 1})
    monkeypatch.setattr(nv, "fetch", lambda *a, **kw: fetch_calls.append((a, kw)))
    with pytest.raises(ValueError, match="nvidia-online-recipe.zip"):
        nv.install(app, None, lambda: False, lambda p, m: None)
    assert fetch_calls == []

    # 3. Persistent .part + mid-stream Range 206 auto-resume for both NVIDIA and AMD
    payload = b"ABCD1234" * 2048
    sha = hashlib.sha256(payload).hexdigest()
    monkeypatch.setitem(nv.WHEELS, "onnxruntime-gpu", ("ort_test.whl", len(payload), sha, ("https://mirrors.aliyun.com/ort_test.whl",)))
    nv_cache = tmp_path / "nv_cache"
    nv_temp = tmp_path / "nv_temp"
    nv_cache.mkdir(); nv_temp.mkdir()
    nv_reqs = []

    class _PartialStream:
        def __init__(self, chunk, status, url, headers):
            self._buf = io.BytesIO(chunk)
            self.status = status
            self._url = url
            self.headers = headers
        def geturl(self): return self._url
        def getcode(self): return self.status
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, n=-1): return self._buf.read(n)

    def _nv_resumable_fetch(url, start_byte=0):
        nv_reqs.append((url, start_byte))
        if start_byte == 0:
            # Server drops mid-stream after sending half the bytes
            return _PartialStream(payload[:4096], 200, url, {"Content-Length": str(len(payload))})
        return _PartialStream(
            payload[start_byte:],
            206,
            url,
            {"Content-Range": f"bytes {start_byte}-{len(payload) - 1}/{len(payload)}"},
        )

    monkeypatch.setattr(nv, "fetch", _nv_resumable_fetch)
    nv_events = []
    nv_prog = []
    got_nv = nv.acquire("onnxruntime-gpu", nv_cache, nv_temp, lambda: False, lambda p, m: nv_prog.append((p, m)), nv_events)
    assert got_nv.read_bytes() == payload
    assert nv_reqs[0][1] == 0 and nv_reqs[1][1] == 4096
    assert nv_reqs[0][0] == nv_reqs[1][0]  # Resumed on same mirror without jumping away!

    # 4. Full-length corrupt wheel MUST unlink .part and report SHA-256 in progress
    bad_payload = b"X" * len(payload)
    bad_prog = []
    def _nv_corrupt_fetch(url, start_byte=0):
        return _PartialStream(bad_payload[start_byte:], 200 if start_byte == 0 else 206, url,
                              {"Content-Length": str(len(payload))} if start_byte == 0 else {"Content-Range": f"bytes {start_byte}-{len(payload)-1}/{len(payload)}"})
    nv_cache2 = tmp_path / "nv_cache2"
    nv_cache2.mkdir()
    monkeypatch.setattr(nv, "fetch", _nv_corrupt_fetch)
    with pytest.raises(ValueError):
        nv.acquire("onnxruntime-gpu", nv_cache2, nv_temp, lambda: False, lambda p, m: bad_prog.append(m), [])
    assert not (nv_cache2 / "ort_test.whl.part").exists()
    assert any("SHA-256" in m for m in bad_prog)

    # 5. AMD ROCm persistent .part Range 206 resume
    monkeypatch.setitem(amd.ROCM_WHEELS, "rocm_sdk_core", {
        "filename": "rocm_test.whl",
        "bytes": len(payload),
        "sha256": sha,
        "url": "https://repo.radeon.com/rocm/rocm_test.whl",
    })
    amd_cache = tmp_path / "amd_cache"
    amd_temp = tmp_path / "amd_temp"
    amd_cache.mkdir(); amd_temp.mkdir()
    amd_reqs = []
    def _amd_resumable_fetch(url, start_byte=0):
        amd_reqs.append(start_byte)
        if start_byte == 0:
            return _PartialStream(payload[:5000], 200, url, {"Content-Length": str(len(payload))})
        return _PartialStream(payload[start_byte:], 206, url, {"Content-Range": f"bytes {start_byte}-{len(payload)-1}/{len(payload)}"})
    monkeypatch.setattr(amd, "fetch", _amd_resumable_fetch)
    got_amd = amd.acquire("rocm_sdk_core", amd_cache, amd_temp, lambda: False, lambda p, m: None, [])
    assert got_amd.read_bytes() == payload
    assert amd_reqs == [0, 5000]

    # 6. ModelTasks supports pause + resume for nvidia_online and amd_online
    qt_app = QApplication.instance() or QApplication([])
    tasks = ModelTasks(qt_app)
    entered = []
    import threading
    ev = threading.Event()
    def _long_nv(cancel, progress):
        entered.append("nv")
        ev.set()
        while not cancel():
            time.sleep(0.02)
        raise InterruptedError("paused")
    assert tasks.start(_long_nv, {}, "nvidia_online") is True
    assert ev.wait(2.0)
    assert tasks.stop("pause") is not False
    deadline = time.monotonic() + 3.0
    while tasks.task is not None and time.monotonic() < deadline:
        qt_app.processEvents()
        time.sleep(0.02)
    assert tasks.stop_reason == "pause" and tasks.resume_action == "nvidia_online"
    ev.clear()
    assert tasks.resume() is True
    assert tasks.action == "nvidia_online"
    tasks.stop("cancel")
    deadline = time.monotonic() + 3.0
    while tasks.task is not None and time.monotonic() < deadline:
        qt_app.processEvents()
        time.sleep(0.02)


def test_v072_all_models_mirror_sources_resume_midstream_and_dead_proxy_fallback(tmp_path, monkeypatch):
    import io
    import urllib.error
    import urllib.request
    from dataclasses import replace
    from lyricsync import local_models as lm
    from lyricsync import online_nvidia as nv
    from lyricsync import online_amd as amd
    from lyricsync import software_update as su

    # 1. ASR mirror includes pinned ModelScope fallback; Tesseract lang files include ghfast.top fallback
    asr_urls = lm.download_urls(lm.ASR, lm.ASR.files[0], "mirror")
    assert asr_urls[0].startswith("https://hf-mirror.com/")
    assert any(u.startswith("https://modelscope.cn/") and lm.ASR_MODEL_SCOPE_REVISION in u for u in asr_urls)
    tess_lang_urls = lm._tesseract_upstream_urls(lm._TESSDATA_FAST_BASE + "jpn.traineddata", "mirror")
    assert tess_lang_urls[0].startswith("https://gh-proxy.com/")
    assert any(u.startswith("https://ghfast.top/") for u in tess_lang_urls)

    # 2. Mid-stream drop in local_models resumes same domestic mirror via Range: bytes=... (never jumps to blocked official!)
    payload = b"MODEL_WEIGHTS_" * 1024
    spec = replace(lm.ASR, files=(lm.ModelFile("model.safetensors", len(payload), hashlib.sha256(payload).hexdigest()),))
    monkeypatch.setitem(lm.CATALOG, spec.id, spec)
    seen = []

    class _Resp(io.BytesIO):
        def __init__(self, chunk, status, url, cr=None):
            super().__init__(chunk)
            self._status = status
            self._url = url
            self.headers = {"Content-Length": str(len(chunk))}
            if cr:
                self.headers["Content-Range"] = cr
        def getcode(self): return self._status
        def geturl(self): return self._url

    class _MidDropOpener:
        def open(self, req, timeout=30):
            url = req.full_url
            rng = req.get_header("Range")
            seen.append((url, rng))
            assert "hf-mirror.com" in url
            if not rng:
                # Truncated stream (server closed after 4096 bytes)
                return _Resp(payload[:4096], 200, url)
            off = int(rng.split("=")[1].split("-")[0])
            return _Resp(payload[off:], 206, url, f"bytes {off}-{len(payload) - 1}/{len(payload)}")

    mgr = lm.ModelManager(tmp_path / "models")
    dest = mgr.download(spec.id, source="mirror", opener=_MidDropOpener())
    assert (dest / "model.safetensors").read_bytes() == payload
    assert seen[0][1] is None and seen[1][1] == "bytes=4096-"

    # 3. Dead system proxy auto-fallback to direct connection across local_models, online_nvidia, online_amd, software_update
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "http://127.0.0.1:1", "http": "http://127.0.0.1:1"})
    monkeypatch.setattr(nv, "getproxies", lambda: {"https": "http://127.0.0.1:1"})
    monkeypatch.setattr(amd, "getproxies", lambda: {"https": "http://127.0.0.1:1"})
    monkeypatch.setattr(nv, "_FORCE_DIRECT", False)
    monkeypatch.setattr(amd, "_FORCE_DIRECT", False)

    opener_calls = []
    class _MockOpener:
        def __init__(self, direct=False):
            self.direct = direct
        def open(self, req, timeout=10):
            opener_calls.append(("direct" if self.direct else "proxy", req.full_url))
            if not self.direct:
                raise urllib.error.URLError(ConnectionRefusedError(10061, "Dead local proxy"))
            return _Resp(b"[]", 200, req.full_url)

    def _fake_build_opener(*handlers):
        is_direct = any(isinstance(h, urllib.request.ProxyHandler) and h.proxies == {} for h in handlers)
        return _MockOpener(direct=is_direct)

    monkeypatch.setattr(urllib.request, "build_opener", _fake_build_opener)
    monkeypatch.setattr(nv, "build_opener", _fake_build_opener)
    monkeypatch.setattr(amd, "build_opener", _fake_build_opener)

    # _ResilientOpener (local_models)
    ro = lm._ResilientOpener(policy="mirror")
    with ro.open(urllib.request.Request("https://hf-mirror.com/x")):
        pass
    assert ("proxy", "https://hf-mirror.com/x") in opener_calls
    assert ("direct", "https://hf-mirror.com/x") in opener_calls

    # online_nvidia.fetch
    opener_calls.clear()
    with nv.fetch("https://mirrors.aliyun.com/pypi/packages/x"):
        pass
    assert ("proxy", "https://mirrors.aliyun.com/pypi/packages/x") in opener_calls
    assert ("direct", "https://mirrors.aliyun.com/pypi/packages/x") in opener_calls

    # online_amd.fetch
    opener_calls.clear()
    with amd.fetch("https://repo.radeon.com/rocm/x"):
        pass
    assert ("proxy", "https://repo.radeon.com/rocm/x") in opener_calls
    assert ("direct", "https://repo.radeon.com/rocm/x") in opener_calls

    # software_update._page
    opener_calls.clear()
    rows = su._page(1)
    assert rows == []
    assert any(kind == "direct" for kind, _ in opener_calls)


@pytest.mark.skipif(not CSC_EXE.is_file(), reason="Windows .NET Framework csc.exe not available")
def test_v072_standalone_offline_updater_upgrades_both_064_and_071(tmp_path):
    import gzip
    bin_dir = tmp_path / "cs_bin"
    bin_dir.mkdir()
    icon = ROOT / "desktop_qt" / "assets" / "app" / "lyria.ico"
    manifest_xml = ROOT / "packaging" / "updater" / "app.manifest"
    safe_cs = ROOT / "packaging" / "updater" / "SafeFiles.cs"
    updater_cs = ROOT / "packaging" / "updater" / "LyriaUpdater.cs"

    patch_stub = bin_dir / "PatchStub.exe"
    res = subprocess.run(
        [
            str(CSC_EXE), "/nologo", "/optimize+", "/utf8output", "/target:winexe", "/platform:x64",
            "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
            "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll",
            "/r:System.Web.Extensions.dll",
            f"/win32icon:{icon}", f"/win32manifest:{manifest_xml}",
            "/define:PATCH_FROM_064", f"/out:{patch_stub}",
            str(safe_cs), str(updater_cs),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert res.returncode == 0, res.stdout + res.stderr

    exe_bytes = b"LYRIA_V072_EXE"
    recipe_bytes = b"RECIPE_ZIP_PAYLOAD"
    rt_bytes = b"SHARED_RUNTIME_FILE"
    app_zip = tmp_path / "app.zip"
    with zipfile.ZipFile(app_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("app/Lyria.exe", exe_bytes)
        zf.writestr("app/_internal/resources/nvidia-online-recipe.zip", recipe_bytes)

    manifest_doc = {
        "schema": 1,
        "version": "v0.7.2",
        "display_version": "v0.7.2 测试版",
        "entry_exe": "app/Lyria.exe",
        "packages": {
            "app": {"asset": "app.zip", "bytes": app_zip.stat().st_size, "sha256": hashlib.sha256(app_zip.read_bytes()).hexdigest()},
        },
        "files": [
            {"path": "app/Lyria.exe", "group": "app", "bytes": len(exe_bytes), "sha256": hashlib.sha256(exe_bytes).hexdigest()},
            {"path": "app/_internal/resources/nvidia-online-recipe.zip", "group": "app", "bytes": len(recipe_bytes), "sha256": hashlib.sha256(recipe_bytes).hexdigest()},
            {"path": "shared-runtime/python.dll", "group": "runtime", "bytes": len(rt_bytes), "sha256": hashlib.sha256(rt_bytes).hexdigest()},
        ],
    }
    mf_bytes = json.dumps(manifest_doc, ensure_ascii=False).encode("utf-8")
    mf_gz = gzip.compress(mf_bytes, compresslevel=9)
    stub_raw = patch_stub.read_bytes()
    app_raw = app_zip.read_bytes()
    updater_exe = bin_dir / "Lyria-v0.7.2-Updater-x64.exe"
    updater_exe.write_bytes(
        stub_raw
        + mf_gz
        + app_raw
        + struct.pack(
            "<16sQQ32sQQ32s",
            b"LYRIA070PATCH\0\0\0",
            len(stub_raw), len(mf_gz), hashlib.sha256(mf_gz).digest(),
            len(stub_raw) + len(mf_gz), len(app_raw), hashlib.sha256(app_raw).digest(),
        )
    )

    # 1. Upgrade v0.6.4 layout
    dir064 = tmp_path / "inst064"
    (dir064 / "v0.6.4").mkdir(parents=True)
    (dir064 / "shared-runtime").mkdir(parents=True)
    (dir064 / "profiles").mkdir(parents=True)
    (dir064 / "v0.6.4" / "Lyria.exe").write_bytes(b"old064")
    (dir064 / "shared-runtime" / "python.dll").write_bytes(rt_bytes)
    (dir064 / "base-files.json").write_text(json.dumps({
        "version": "0.6.4",
        "files": [{"path": "v0.6.4/Lyria.exe", "bytes": 6, "sha256": hashlib.sha256(b"old064").hexdigest()}],
    }), encoding="utf-8")
    (dir064 / "profiles" / "prefs.txt").write_text("KEEP_064", encoding="utf-8")

    r064 = subprocess.run([str(updater_exe), "--dir", str(dir064), "--silent"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r064.returncode == 0, r064.stdout + r064.stderr
    assert (dir064 / "app" / "Lyria.exe").read_bytes() == exe_bytes
    assert (dir064 / "app" / "_internal" / "resources" / "nvidia-online-recipe.zip").read_bytes() == recipe_bytes
    assert not (dir064 / "v0.6.4").exists()
    assert not (dir064 / "base-files.json").exists()
    assert (dir064 / "profiles" / "prefs.txt").read_text(encoding="utf-8") == "KEEP_064"

    # 2. Upgrade v0.7.1 layout (passing app/ subdirectory to test root normalization, missing recipe & retired app file)
    dir071 = tmp_path / "inst071"
    (dir071 / "app").mkdir(parents=True)
    (dir071 / "shared-runtime").mkdir(parents=True)
    (dir071 / "profiles").mkdir(parents=True)
    (dir071 / "accelerators" / "nvidia").mkdir(parents=True)
    (dir071 / "app" / "Lyria.exe").write_bytes(b"old071")
    (dir071 / "app" / "old_071_only.txt").write_bytes(b"retired_071")
    (dir071 / "shared-runtime" / "python.dll").write_bytes(rt_bytes)
    (dir071 / "profiles" / "prefs.txt").write_text("KEEP_071", encoding="utf-8")
    (dir071 / "accelerators" / "nvidia" / "keep.txt").write_text("KEEP_CUDA", encoding="utf-8")
    (dir071 / "manifest.json").write_text(json.dumps({
        "schema": 1,
        "version": "v0.7.1",
        "files": [
            {"path": "app/Lyria.exe", "group": "app", "bytes": 6, "sha256": hashlib.sha256(b"old071").hexdigest()},
            {"path": "app/old_071_only.txt", "group": "app", "bytes": 11, "sha256": hashlib.sha256(b"retired_071").hexdigest()},
            {"path": "shared-runtime/python.dll", "group": "runtime", "bytes": len(rt_bytes), "sha256": hashlib.sha256(rt_bytes).hexdigest()},
        ],
    }), encoding="utf-8")

    r071 = subprocess.run([str(updater_exe), "--dir", str(dir071 / "app"), "--silent"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r071.returncode == 0, r071.stdout + r071.stderr
    assert (dir071 / "app" / "Lyria.exe").read_bytes() == exe_bytes
    assert (dir071 / "app" / "_internal" / "resources" / "nvidia-online-recipe.zip").read_bytes() == recipe_bytes
    assert not (dir071 / "app" / "old_071_only.txt").exists()
    assert (dir071 / "profiles" / "prefs.txt").read_text(encoding="utf-8") == "KEEP_071"
    assert (dir071 / "accelerators" / "nvidia" / "keep.txt").read_text(encoding="utf-8") == "KEEP_CUDA"

    # 3. Verify build script artifact naming
    build_src = (ROOT / "packaging" / "build_v072_release.py").read_text(encoding="utf-8")
    assert '"Lyria-v0.7.2-Updater-x64.exe"' in build_src
    assert '"Lyria-v0.7.2-Update-from-0.6.4.exe"' not in build_src


def test_v072_full_titlebar_drag_and_persistent_scrollbar(qt_app, tmp_path, monkeypatch):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QPointingDevice, QWheelEvent
    from PySide6.QtQuickControls2 import QQuickStyle
    from desktop_qt.window_chrome import WindowChromeController
    from tools.qt_event_loop_wait import wait_until

    QQuickStyle.setStyle("Basic")
    chrome = WindowChromeController(platform_name="windows")
    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda items: warnings.extend(str(w.toString()) for w in items))
    bridge = Bridge(storage_dir=tmp_path / "qml_v072_chrome_scroll")
    win = None
    try:
        bridge._startup_visible = False
        bridge._refresh(False)
        engine.rootContext().setContextProperty("bridge", bridge)
        engine.rootContext().setContextProperty("windowChrome", chrome)
        engine.load(QUrl.fromLocalFile(str(QML_ROOT / "Main.qml")))
        assert engine.rootObjects(), "Main.qml failed to load"
        win = engine.rootObjects()[0]
        wait_until(lambda: win.isVisible() and not chrome._bounds_policy.timer.isActive(), timeout_ms=1000)
        win.resize(1280, 860)
        delay(80)

        # 1. Persistent ScrollBar on SettingsPage never fades out after 450+200ms idle or smooth wheel
        win.setProperty("workspace", "settings")
        delay(120)
        settings_flick = _find(win, "settingsFlickable")
        sbar = _find(win, "settingsScrollBar")
        assert settings_flick is not None and sbar is not None
        delay(760)
        assert sbar.isVisible() is True
        assert float(sbar.property("size")) < 1.0
        sbar_content = sbar.property("contentItem")
        assert sbar_content is not None and float(sbar_content.property("opacity")) >= 0.99

        wheel_pt = settings_flick.mapToScene(QPointF(settings_flick.width() * 0.5, settings_flick.height() * 0.5))
        wheel_ev = QWheelEvent(
            wheel_pt,
            win.mapToGlobal(wheel_pt.toPoint()),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
            Qt.MouseEventSource.MouseEventNotSynthesized,
            QPointingDevice.primaryPointingDevice(),
        )
        qt_app.sendEvent(win, wheel_ev)
        delay(760)
        assert float(settings_flick.property("contentY")) > 20.0
        assert sbar.isVisible() is True
        assert float(sbar_content.property("opacity")) >= 0.8

        win.setProperty("workspace", "make")
        delay(60)

        # Clean untouched new project hides top-right save status label; borderless underlineStyle enabled
        home_btn = _find(win, "homeButton")
        undo_btn = _find(win, "titleUndoButton")
        redo_btn = _find(win, "titleRedoButton")
        save_btn = _find(win, "titleSaveButton")
        edit_btn = _find(win, "editMenuButton")
        left_underline = _find(win, "leftTitleUnderline")
        status_lbl = _find(win, "titleProjectSaveState")
        assert all(x is not None for x in (home_btn, undo_btn, redo_btn, save_btn, edit_btn, left_underline, status_lbl))
        for btn in (home_btn, _find(win, "fileMenuButton"), undo_btn, redo_btn, save_btn):
            assert btn.property("underlineStyle") is True
        assert status_lbl.isVisible() is False

        # 2. Main titlebar & project header: click still works, drag from left/right button regions moves window!
        moves: list[bool] = []
        monkeypatch.setattr(win, "startSystemMove", lambda: moves.append(True) or True)

        file_btn = _find(win, "fileMenuButton")
        file_menu = win.findChild(QObject, "fileMenu")
        assert file_btn is not None and file_menu is not None

        # Normal click on top-left File menu opens menu without moving window
        _click_item(win, file_btn)
        delay(40)
        assert file_menu.property("visible") is True
        assert len(moves) == 0
        QTest.keyClick(win, Qt.Key.Key_Escape)
        delay(30)
        if file_menu.property("opened"):
            QMetaObject.invokeMethod(file_menu, "close")
        wait_until(lambda: not file_menu.property("opened") and not file_menu.property("visible"), timeout_ms=600)

        def _drag_from(target_win, item, dx=32, dy=0):
            pt = item.mapToScene(QPointF(item.width() * 0.5, item.height() * 0.5)).toPoint()
            QTest.mousePress(target_win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt)
            QTest.mouseMove(target_win, pt + QPoint(dx, dy), 20)
            QTest.mouseRelease(target_win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt + QPoint(dx, dy))
            delay(40)

        # Drag starting on top-left File menu button moves window & does NOT open menu
        _drag_from(win, file_btn, dx=32)
        assert len(moves) == 1
        assert file_menu.property("visible") is False

        # Drag starting on top-right Save button moves window
        save_btn = _find(win, "titleSaveButton")
        assert save_btn is not None
        _drag_from(win, save_btn, dx=-32)
        assert len(moves) == 2

        # Drag starting on secondary projectHeader strip moves window
        proj_hdr = _find(win, "projectHeader")
        assert proj_hdr is not None
        _drag_from(win, proj_hdr, dx=32)
        assert len(moves) == 3

        # Press on WindowControls close button and drag off MUST NOT trigger window move!
        close_btn = _find(win, "windowClose")
        assert close_btn is not None
        _drag_from(win, close_btn, dx=-32, dy=20)
        assert len(moves) == 3

        # 3. DetachedVideoWindow: left zoom pill & right always-on-top button both allow drag without toggling!
        assert bridge.command("media.open", {"path": str(ROOT / "examples/synthetic_mv.mp4")})
        for _ in range(80):
            if bridge.media.get("ready"):
                break
            delay(40)
        assert bridge.command("view.setVideoDetached", {"detached": True})
        delay(100)
        det_win = _find(win, "detachedVideoWin")
        assert det_win is not None and det_win.isVisible() is True
        det_moves: list[bool] = []
        monkeypatch.setattr(det_win, "startSystemMove", lambda: det_moves.append(True) or True)

        zoom_pill = _find(det_win, "detachedZoomPill")
        top_btn = _find(det_win, "detachedAlwaysOnTopBtn")
        assert zoom_pill is not None and top_btn is not None
        zoom_before = float(det_win.property("zoomScale"))
        top_before = bool(det_win.property("alwaysOnTop"))

        _drag_from(det_win, zoom_pill, dx=32)
        assert len(det_moves) == 1
        assert float(det_win.property("zoomScale")) == zoom_before

        _drag_from(det_win, top_btn, dx=-32)
        assert len(det_moves) == 2
        assert bool(det_win.property("alwaysOnTop")) == top_before

        assert bridge.command("view.setVideoDetached", {"detached": False})
        delay(60)

        # 4. Hovering top menu buttons glides leftTitleUnderline & fast hover across Edit -> Subtitle -> Tools stays on Tools
        file_center = file_btn.mapToScene(QPointF(file_btn.width() * 0.5, file_btn.height() * 0.5)).toPoint()
        QTest.mouseMove(win, file_center)
        wait_until(lambda: float(left_underline.property("opacity")) > 0.5, timeout_ms=700)
        x_file = float(left_underline.property("x"))

        edit_center = edit_btn.mapToScene(QPointF(edit_btn.width() * 0.5, edit_btn.height() * 0.5)).toPoint()
        QTest.mouseMove(win, edit_center)
        wait_until(lambda: float(left_underline.property("x")) > x_file + 10.0, timeout_ms=900)

        left_strip = _find(win, "leftTitleNavStrip")
        sub_btn = _find(win, "subtitleMenuButton")
        tools_btn = _find(win, "toolsMenuButton")
        edit_menu = win.findChild(QObject, "editMenu")
        tools_menu = win.findChild(QObject, "toolsMenu")
        assert all(x is not None for x in (left_strip, sub_btn, tools_btn, edit_menu, tools_menu))

        _click_item(win, file_btn)
        wait_until(lambda: file_menu.property("opened") is True, timeout_ms=800)
        QTest.mouseMove(win, edit_center)
        delay(30)
        QTest.mouseMove(win, sub_btn.mapToScene(QPointF(sub_btn.width() * 0.5, sub_btn.height() * 0.5)).toPoint())
        delay(30)
        QTest.mouseMove(win, tools_btn.mapToScene(QPointF(tools_btn.width() * 0.5, tools_btn.height() * 0.5)).toPoint())
        delay(260)

        assert tools_menu.property("opened") is True
        assert edit_menu.property("opened") is False
        assert file_menu.property("opened") is False
        tools_x_in_strip = float(tools_btn.mapToItem(left_strip, QPointF(0, 0)).x())
        edit_right_in_strip = float(edit_btn.mapToItem(left_strip, QPointF(0, 0)).x()) + float(edit_btn.width())
        assert float(left_underline.property("x")) > edit_right_in_strip
        assert abs(float(left_underline.property("x")) - tools_x_in_strip) <= 16.0

        QMetaObject.invokeMethod(tools_menu, "close")
        wait_until(lambda: not tools_menu.property("opened") and not tools_menu.property("visible"), timeout_ms=600)

        assert bridge.command("row.add", {"text": "test", "start": 0.0, "end": 1.0})
        wait_until(lambda: status_lbl.isVisible() is True, timeout_ms=600)
        assert status_lbl.property("text") == "●  未保存"

        assert not warnings, warnings
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)
        if win is not None:
            win.setProperty("allowClose", True)
            win.close()
        engine.clearComponentCache()
        del engine
        qt_app.processEvents()


def test_v072_software_update_digest_and_sha_flags(qt_app, tmp_path):
    from desktop_qt.software_update_dialog import UpdateController
    from lyricsync import software_update as su

    mf_sha = "a" * 64
    app_sha = "b" * 64
    rt_sha = "c" * 64
    tag = "v9.9.9"
    row = {
        "tag_name": tag,
        "draft": False,
        "prerelease": True,
        "body": "mirror test",
        "assets": [
            {
                "name": f"Lyria-{tag}-Beta-Setup-x64.exe",
                "state": "uploaded",
                "browser_download_url": su.installer_url(tag, f"Lyria-{tag}-Beta-Setup-x64.exe"),
            },
            {
                "name": "manifest.json",
                "state": "uploaded",
                "browser_download_url": su.release_asset_url(tag, "manifest.json"),
                "digest": f"sha256:{mf_sha}",
            },
            {
                "name": "app.zip",
                "state": "uploaded",
                "browser_download_url": su.release_asset_url(tag, "app.zip"),
                "digest": f"sha256:{app_sha}",
            },
            {
                "name": "runtime.zip",
                "state": "uploaded",
                "browser_download_url": su.release_asset_url(tag, "runtime.zip"),
                "digest": f"sha256:{rt_sha}",
            },
        ],
    }
    status = su.select_release([row], current="0.7.1")
    assert status.state == "available"
    assert status.manifest_sha256 == mf_sha
    assert status.app_zip_sha256 == app_sha
    assert status.runtime_zip_sha256 == rt_sha

    fake_updater = tmp_path / "LyriaUpdater.exe"
    fake_updater.write_bytes(b"MZ")
    launched: list[list[str]] = []
    bridge = Bridge(storage_dir=tmp_path / "upd_sha_test")
    try:
        ctrl = UpdateController(bridge, updater_locator=lambda: fake_updater, launcher=lambda cmd: launched.append(list(cmd)))
        ctrl.status = status
        assert ctrl.apply_in_place_update(install_root=tmp_path, exit_after_launch=False) is True
        assert len(launched) == 1
        cmd = launched[0]
        assert cmd[cmd.index("--manifest-sha256") + 1] == mf_sha
        assert cmd[cmd.index("--app-sha256") + 1] == app_sha
        assert cmd[cmd.index("--runtime-sha256") + 1] == rt_sha
        ctrl.stop()
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)


def test_bridge_glow_and_fade_presets_nest_when_collapse_fx_is_off(qt_app, tmp_path):
    bridge = Bridge(storage_dir=tmp_path / "glow_fade_nest")
    try:
        assert bridge.command("view.setFullWidth", {"active": True})
        assert bridge._collapse_fx_full_width is False
        assert bridge._effective_collapse_fx() is False

        # Order A: Sample cue -> Glow preset -> Fade preset + Transform + Clip (only L1 selected)
        assert bridge.command("ass.createSampleCue", {})
        main_id = bridge.selected
        assert main_id
        assert bridge.command("ass.applyPreset", {"presetId": "glow_moonlit_lilac", "scope": "selected"})
        bridge._hold_selection(main_id)
        assert bridge.command("ass.applyPreset", {"presetId": "fad_soft_standard", "scope": "selected"})
        assert bridge.command("ass.applyTransform", {"frz": 12})
        assert bridge.command("ass.applyClip", {"x1": 200, "y1": 600, "x2": 1600, "y2": 980})

        p = bridge.document.project
        glow_rows = [m for m in p.mappings if m.id.startswith("glow-")]
        assert len(glow_rows) == 1
        glow_id = glow_rows[0].id
        fx_map = p.settings["cue_ass_effects"]
        for cid in (glow_id, main_id):
            prefix = fx_map[cid]["prefix_tags"]
            assert r"\fad(200,200)" in prefix
            assert r"\frz12" in prefix
            assert r"\clip(200,600,1600,980)" in prefix

        ass_both = export.render_project_ass(p)
        dlgs = [ln for ln in ass_both.splitlines() if ln.startswith("Dialogue:")]
        assert len(dlgs) == 2
        assert all(r"\fad(200,200)" in ln and r"\frz12" in ln and r"\clip(200,600,1600,980)" in ln for ln in dlgs)

        # Clear fade removes \fad from BOTH L0 and L1; clearGlow preserves transform & clip on L1
        assert bridge.command("ass.applyFade", {"clear": True})
        fx_map = bridge.document.project.settings["cue_ass_effects"]
        for cid in (glow_id, main_id):
            assert r"\fad" not in fx_map[cid]["prefix_tags"]

        assert bridge.command("ass.clearGlow", {"scope": "selected"})
        assert all(not m.id.startswith("glow-") for m in bridge.document.project.mappings)
        main_after = bridge.document.project.settings["cue_ass_effects"][main_id]["prefix_tags"]
        assert r"\frz12" in main_after and r"\clip(200,600,1600,980)" in main_after

        # Order B: Add new cue -> Fade preset first -> Glow preset -> adjust Glow blur
        assert bridge.command("row.add", {"text": "先淡入后光晕", "start": 4.0, "end": 7.0})
        second_id = bridge.selected
        assert second_id and second_id != main_id
        assert bridge.command("ass.applyPreset", {"presetId": "fad_soft_standard", "scope": "selected"})
        assert bridge.command("ass.applyPreset", {"presetId": "glow_moonlit_lilac", "scope": "selected"})
        assert bridge.command("ass.applyGlow", {"scope": "selected", "blur": 18.0})

        p2 = bridge.document.project
        fx2 = p2.settings["cue_ass_effects"]
        glow2 = [
            m.id for m in p2.mappings
            if str((fx2.get(m.id) or {}).get("effect", "")).endswith(f":{second_id}")
        ]
        assert len(glow2) == 1
        assert r"\fad(200,200)" in fx2[glow2[0]]["prefix_tags"]
        assert r"\fad(200,200)" in fx2[second_id]["prefix_tags"]
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)


def test_v072_hotfix_all_in_one_nine_fixes_regression(qt_app, tmp_path):
    from PySide6.QtGui import QImage
    from PySide6.QtMultimedia import QVideoSink
    from desktop_qt.shortcut_registry import load_ui_preferences
    from lyricsync.capsule_pairing import merge_source_groups, operate, seed_sources_from_reference_lyrics, sources, state
    from lyricsync.frames import FrameIndex
    from lyricsync.model import Lyric, Mapping, Project, Translation
    from tools.qt_event_loop_wait import wait_until

    bridge = Bridge(storage_dir=tmp_path / "all_in_one_fixes")
    try:
        # #1 simultaneousLines accepts JS float numbers (2.0, 3.0) and rejects non-integers / out-of-range
        assert bridge.command("settings.set", {"key": "simultaneousLines", "value": 2.0})
        assert bridge.document.project.settings["simultaneous_lines"] == 2
        assert bridge.command("settings.set", {"key": "simultaneousLines", "value": 3.0})
        assert bridge.document.project.settings["simultaneous_lines"] == 3
        assert not bridge.command("settings.set", {"key": "simultaneousLines", "value": 2.5})
        assert not bridge.command("settings.set", {"key": "simultaneousLines", "value": 4.0})
        assert bridge.command("settings.set", {"key": "simultaneousLines", "value": 1.0})

        # Setup media index for #2, #5, #8, #9
        bridge.document.project.video = {"path": "demo.mp4", "duration": 10.0, "width": 1280, "height": 720, "fps": 10.0}
        bridge.document.project.inputs = {"video": "demo.mp4"}
        bridge.media_controller.index = FrameIndex([n * 0.1 for n in range(100)], 10.0)
        bridge.media_controller._state.update(ready=True, loaded=True, displayedFrame=20, requestedFrame=20, positionSeconds=1.9)

        # #2 Folded FX group drag-boundary & text edit must not deadlock with open editor.activity
        assert bridge._effective_collapse_fx() is True
        p_fold = Project(
            translations=[Translation("tf", "俄文原文特效测试")],
            mappings=[Mapping("mf", ["tf"], start=1.0, end=4.0)],
            video={"path": "demo.mp4", "duration": 10.0, "width": 1280, "height": 720, "fps": 10.0},
            inputs={"video": "demo.mp4"},
        )
        bridge._adopt_project(p_fold, "加载折叠特效句")
        main_id = "mf"
        bridge._hold_selection(main_id)
        bridge._refresh()
        assert bridge.command("ass.applyPreset", {"presetId": "glow_moonlit_lilac", "scope": "selected"})
        assert bridge.command("editor.activity", {"id": "edge:" + main_id, "active": True, "composing": False})
        assert bridge.history.group is not None
        assert bridge.command("row.setBoundary", {"id": main_id, "edge": "last", "frame": 30})
        assert bridge.document.project.mappings[1].end == pytest.approx(3.0)
        assert bridge.command("editor.activity", {"id": main_id, "active": True, "composing": True})
        assert bridge.command("row.edit", {"id": main_id, "text": "俄文修改无死锁"})
        bridge.command("editor.activity", {"id": main_id, "active": False, "composing": False})
        assert bridge.history.group is None

        # #9 Multi-layer glow stack + gradient protection + fade mirrors across ALL stacked glow layers + overlap bucket
        assert bridge.command("ass.applyGlow", {
            "scope": "selected", "blur": 12.0, "glowColor": "#FFD452", "offsetX": 4.0, "offsetY": 5.0, "stack": True,
        })
        glows_now = [m.id for m in bridge.document.project.mappings if m.id.startswith("glow-")]
        assert len(glows_now) == 2
        bridge._hold_selection(glows_now[0])
        assert bridge.command("ass.applyFade", {"fadeInMs": 220, "fadeOutMs": 220})
        fx_all = bridge.document.project.settings["cue_ass_effects"]
        for cid in (*glows_now, main_id):
            assert r"\fad(220,220)" in fx_all[cid]["prefix_tags"]
        # Gradient on glow row automatically targets parent L1 without overwriting glow color
        assert bridge.command("ass.applyGradient", {"ids": [glows_now[0]], "startColor": "#FF0000", "endColor": "#00FF00"})
        assert r"\1c" in bridge.document.project.mappings[-1].text_override
        assert bridge.command("ass.clearGlow", {"scope": "selected"})
        assert not any(m.id.startswith("glow-") for m in bridge.document.project.mappings)

        # Overlap check allows distinct styles / speakers / explicit \pos co-existence
        p_ov = Project(
            translations=[Translation("ov1", r"{\pos(200,200)}A"), Translation("ov2", r"{\pos(600,200)}B")],
            mappings=[
                Mapping("m_ov1", ["ov1"], start=1.0, end=3.0),
                Mapping("m_ov2", ["ov2"], start=1.5, end=3.5),
            ],
            video={"path": "demo.mp4", "duration": 10.0, "width": 1280, "height": 720, "fps": 10.0},
        )
        bridge._adopt_project(p_ov, "测试分位置同屏")
        bridge._refresh()
        rows_ov = {r["id"]: r for r in bridge._all_rows}
        assert rows_ov["m_ov1"]["overlap"] is False and rows_ov["m_ov2"]["overlap"] is False

        # #5 Manual timing mode (D key) fills selected untimed row and jumps to next untimed row
        p_ut = Project(
            translations=[Translation("tu1", "第一句无轴"), Translation("tu2", "第二句无轴")],
            mappings=[Mapping("mu1", ["tu1"]), Mapping("mu2", ["tu2"])],
            video={"path": "demo.mp4", "duration": 10.0, "width": 1280, "height": 720, "fps": 10.0},
            inputs={"video": "demo.mp4"},
        )
        bridge._adopt_project(p_ut, "无轴测试")
        bridge._hold_selection("mu1")
        bridge._refresh()
        assert bridge.command("timeline.manualMode", {"enabled": True})
        bridge.media_controller._state.update(displayedFrame=10, requestedFrame=10)
        assert bridge.command("timeline.manualMark", {})
        bridge.media_controller._state.update(displayedFrame=25, requestedFrame=25)
        assert bridge.command("timeline.manualMark", {})
        assert len(bridge.document.project.mappings) == 2
        assert (bridge.document.project.mappings[0].start, bridge.document.project.mappings[0].end) == pytest.approx((0.9, 2.5))
        assert bridge.selected == "mu2"

        # #3 Capsule pairing: reference lyrics seed, source re-insert ordering, and 2->1 source merge
        p_cap = Project(
            lyrics=[
                Lyric("l1", "JP1", 1.0, 2.0),
                Lyric("l2", "JP2", 2.1, 3.0),
                Lyric("l3", "JP3", 3.1, 4.0),
            ],
            mappings=[Mapping("zh_row", [], text_override="第一句中文与第二句中文")],
        )
        seeded = seed_sources_from_reference_lyrics(p_cap)
        assert len(sources(seeded)) == 3
        assert len(seeded.translations) == 1
        d1 = operate(seeded, "source", ids=[s["id"] for s in sources(seeded)])
        gids = [g["id"] for g in state(d1)["groups"]]
        # Remove middle (index 1), then re-add: must return to index 1, not append at end
        d2 = operate(d1, "remove", ids=[gids[1]])
        d3 = operate(d2, "source", ids=[sources(d2)[1]["id"]])
        assert [g["cue_id"] for g in state(d3)["groups"]] == [s["id"] for s in sources(d3)]
        # Merge first two JP slots into 1 paired slot
        gids3 = [g["id"] for g in state(d3)["groups"]]
        d4 = merge_source_groups(d3, gids3[:2])
        assert len(d4.mappings) == 2
        assert (d4.mappings[0].start, d4.mappings[0].end) == pytest.approx((1.0, 3.0))
        assert d4.mappings[0].text_override == "JP1\nJP2"

        # #7 Graphics backend pref persistence + independent QVideoFrame dispatch per sink
        assert bridge.command("settings.set", {"key": "graphicsBackend", "value": "opengl"})
        assert bridge.state["settings"]["graphicsBackend"] == "opengl"
        assert load_ui_preferences(tmp_path / "all_in_one_fixes")["graphicsBackend"] == "opengl"
        s1, s2 = QVideoSink(), QVideoSink()
        seen_frames = []
        s1.videoFrameChanged.connect(lambda f: seen_frames.append(("s1", f)))
        s2.videoFrameChanged.connect(lambda f: seen_frames.append(("s2", f)))
        bridge.media_controller.attach_sink(s1)
        bridge.media_controller.attach_sink(s2)
        img = QImage(32, 18, QImage.Format.Format_RGBA8888)
        img.fill(0xFF8844FF)
        bridge.media_controller._push_video_image(img, start_us=100, end_us=200)
        f_s1 = [f for tag, f in seen_frames if tag == "s1"][-1]
        f_s2 = [f for tag, f in seen_frames if tag == "s2"][-1]
        assert f_s1.isValid() and f_s2.isValid() and f_s1 is not f_s2
        bridge.media_controller.detach_sink(s1)
        bridge.media_controller.detach_sink(s2)

        # #8 LRC tail fill + overflow notice when media loaded
        lrc_file = tmp_path / "clip_test.lrc"
        lrc_file.write_text("[00:01.00]第一句\n[00:06.00]末句缺出点\n[00:15.00]超长句\n", encoding="utf-8")
        p_blank = Project(
            video={"path": "demo.mp4", "duration": 10.0, "width": 1280, "height": 720, "fps": 10.0},
            inputs={"video": "demo.mp4"},
        )
        bridge._adopt_project(p_blank, "准备LRC测试")
        assert bridge.command("input.import", {"role": "translation", "path": str(lrc_file)})
        wait_until(lambda: not bridge.state["task"]["running"], timeout_ms=4000)
        assert "超出当前媒体总时长" in bridge.state["status"]
        lrc_tail = tmp_path / "fit_tail.lrc"
        lrc_tail.write_text("[00:01.00]第一句\n[00:08.00]末句自动补尾\n", encoding="utf-8")
        bridge._adopt_project(Project(
            video={"path": "demo.mp4", "duration": 10.0, "width": 1280, "height": 720, "fps": 10.0},
            inputs={"video": "demo.mp4"},
        ), "准备LRC补尾测试")
        assert bridge.command("input.import", {"role": "translation", "path": str(lrc_tail)})
        wait_until(lambda: not bridge.state["task"]["running"], timeout_ms=4000)
        assert bridge.document.project.mappings[-1].end == pytest.approx(10.0)
    finally:
        bridge.shutdown()
        bridge.wait_for_shutdown(qt_app)



