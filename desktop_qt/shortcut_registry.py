"""AE + PR + Aegisub + Lyria Classic shortcut registry & conflict resolution."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any

from lyricsync.storage import atomic_json, confined_storage_file

PREFS_FILENAME = "ui-preferences.json"

CONFLICT_GROUPS: tuple[dict[str, str], ...] = (
    {
        "id": "ctrlArrows",
        "keyLabel": "Ctrl + ← / →",
        "title": "Ctrl + 左右方向键",
        "aePrDesc": "时间轴逐帧步进（±1 帧，AE 标准习惯）",
        "aegisubDesc": "跳到上 / 下一个字幕切点边界（Aegisub 标准）",
    },
    {
        "id": "vchTools",
        "keyLabel": "V / C / H",
        "title": "V / C / H 单键工具组",
        "aePrDesc": "切换时间轴工具（V 选择 · C 剃刀 · H 手形抓手）",
        "aegisubDesc": "Aegisub 打轴辅助（C 加前导音 · V 加尾音 · H 暂停播放）",
    },
    {
        "id": "sKey",
        "keyLabel": "S",
        "title": "S 单键行为",
        "aePrDesc": "开关时间轴磁吸吸附（Snap，PR 标准）",
        "aegisubDesc": "播放当前选中句（Aegisub 音频选区试听）",
    },
    {
        "id": "qwedrKeys",
        "keyLabel": "Q / W / E / D / R",
        "title": "左手 Q W E D R 打轴区",
        "aePrDesc": "保留 D 键手动打点标记与常规时间轴编辑（Shift+Space 试听当前句）",
        "aegisubDesc": "黄金左手边界试听（Q 入点前 · W 出点后 · E 句首 · D 句尾 500ms · R 整句）",
    },
    {
        "id": "zxgKeys",
        "keyLabel": "Z / X / G",
        "title": "左下 Z X G 切句确认区",
        "aePrDesc": "保持单键空闲，防时间轴误触",
        "aegisubDesc": "Z / X 切换上/下一句 · G 确认提交当前句并跳下一句",
    },
    {
        "id": "ctrlPF2",
        "keyLabel": "Ctrl + P / F2",
        "title": "Ctrl + P 与 F2 功能归属",
        "aePrDesc": "Ctrl+P 快捷命令搜索 · F2 编辑当前歌词文字",
        "aegisubDesc": "Ctrl+P 播放/暂停（搜索改至 Ctrl+Shift+P）· F2 保存工程",
    },
)

DEFAULT_CONFLICTS: dict[str, str] = {g["id"]: "ae_pr" for g in CONFLICT_GROUPS}

# Fixed built-in shortcuts that cannot be rebound directly, checked for conflict safety.
RESERVED_SHORTCUTS: tuple[tuple[str, str, str], ...] = (
    ("reserved_selectAll", "全选字幕行（固定）", "Ctrl+A"),
    ("reserved_splitAtMarker", "按标记点切分句子（固定）", "F6"),
    ("reserved_redoStd", "重做（系统标准）", "Ctrl+Y"),
    *(
        (f"reserved_speaker_{num}", f"指派 / 清除说话人 {num}（固定）", f"Alt+{num}")
        for num in range(10)
    ),
)

# Action catalog: (id, category, label, default_ae_pr, default_aegisub, default_classic, conflict_group_or_empty)
ACTION_DEFINITIONS: tuple[tuple[str, str, str, str, str, str, str], ...] = (
    # 播放与试听
    ("playPause", "播放与试听", "播放 / 暂停", "Space", "Space", "Space", ""),
    ("stepPrevFrame", "播放与试听", "后退 1 帧", "Left", "Left", "Left", ""),
    ("stepNextFrame", "播放与试听", "前进 1 帧", "Right", "Right", "Right", ""),
    ("stepPrev5Frames", "播放与试听", "后退 5 帧", "Shift+Left", "Shift+Left", "Shift+Left", ""),
    ("stepNext5Frames", "播放与试听", "前进 5 帧", "Shift+Right", "Shift+Right", "Shift+Right", ""),
    ("stepPrev10Frames", "播放与试听", "后退 10 帧", "Ctrl+Shift+Left", "Alt+Left", "Ctrl+Shift+Left", ""),
    ("stepNext10Frames", "播放与试听", "前进 10 帧", "Ctrl+Shift+Right", "Alt+Right", "Ctrl+Shift+Right", ""),
    ("ctrlArrowLeft", "播放与试听", "时间轴逐帧后退 1 帧", "Ctrl+Left", "", "", "ctrlArrows"),
    ("ctrlArrowRight", "播放与试听", "时间轴逐帧前进 1 帧", "Ctrl+Right", "", "", "ctrlArrows"),
    ("jumpPrevBoundary", "播放与试听", "跳至上一字幕切点边界", "Up", "Ctrl+Left", "Up", "ctrlArrows"),
    ("jumpNextBoundary", "播放与试听", "跳至下一字幕切点边界", "Down", "Ctrl+Right", "Down", "ctrlArrows"),
    ("jumpCueIn", "播放与试听", "跳到当前句入点", "Ctrl+1", "Ctrl+1", "Ctrl+1", ""),
    ("jumpCueOut", "播放与试听", "跳到当前句出点", "Ctrl+2", "Ctrl+2", "Ctrl+2", ""),
    ("speedDown", "播放与试听", "降低播放倍速", "Alt+-", "Alt+-", "Alt+-", ""),
    ("speedUp", "播放与试听", "提高播放倍速", "Alt+=", "Alt+=", "Alt+=", ""),
    ("speedReset", "播放与试听", "恢复 1.0x 正常倍速", "Alt+Backspace", "Alt+Backspace", "Alt+Backspace", ""),
    ("auditionLine", "播放与试听", "试听当前选中句", "Shift+Space", "R", "Shift+Space", "qwedrKeys"),
    ("auditionLineAlt", "播放与试听", "试听当前选中句（副键）", "", "S", "", "sKey"),
    ("auditionBeforeIn", "播放与试听", "试听入点前 500ms", "", "Q", "", "qwedrKeys"),
    ("auditionAfterOut", "播放与试听", "试听出点后 500ms", "", "W", "", "qwedrKeys"),
    ("auditionBegin", "播放与试听", "试听句首 500ms", "", "E", "", "qwedrKeys"),
    ("auditionEnd", "播放与试听", "试听句尾 500ms", "", "D", "", "qwedrKeys"),
    ("pauseMedia", "播放与试听", "暂停播放（副键）", "", "H", "", "vchTools"),
    ("playPauseAlt", "播放与试听", "播放 / 暂停（副键）", "", "Ctrl+P", "", "ctrlPF2"),

    # 时间轴与打轴工具
    ("toolSelect", "时间轴与打轴", "选择工具", "V", "", "V", "vchTools"),
    ("toolRazor", "时间轴与打轴", "剃刀切分工具", "C", "", "C", "vchTools"),
    ("toolHand", "时间轴与打轴", "手形抓手工具", "H", "", "H", "vchTools"),
    ("toggleSnap", "时间轴与打轴", "开关时间轴磁吸", "S", "", "", "sKey"),
    ("manualMark", "时间轴与打轴", "手动打轴模式打点", "D", "", "D", "qwedrKeys"),
    ("karaokeTap", "时间轴与打轴", "卡拉 OK 逐字顺序敲拍打点", "B", "B", "B", ""),
    ("addMarker", "时间轴与打轴", "在当前帧添加标记点", "M", "M", "M", ""),
    ("razorAtPlayhead", "时间轴与打轴", "在播放指针处切分当前句", "Ctrl+Shift+D", "Ctrl+Shift+D", "Ctrl+Shift+D", ""),
    ("trimInToPlayhead", "时间轴与打轴", "裁切当前句入点到指针", "Alt+[", "Alt+[", "[", ""),
    ("trimOutToPlayhead", "时间轴与打轴", "裁切当前句出点到指针", "Alt+]", "Alt+]", "]", ""),
    ("setInAtVideo", "时间轴与打轴", "设当前帧为本句入点", "Ctrl+3", "Ctrl+3", "Ctrl+3", ""),
    ("setOutAtVideo", "时间轴与打轴", "设当前帧为本句出点", "Ctrl+4", "Ctrl+4", "Ctrl+4", ""),
    ("shiftInToPlayhead", "时间轴与打轴", "整句平移入点对齐指针", "[", "[", "Shift+[", ""),
    ("shiftOutToPlayhead", "时间轴与打轴", "整句平移出点对齐指针", "]", "]", "Shift+]", ""),
    ("leadInExtend", "时间轴与打轴", "句首向前加 150ms 前导音", "", "C", "", "vchTools"),
    ("leadOutExtend", "时间轴与打轴", "句尾向后加 150ms 尾音", "", "V", "", "vchTools"),
    ("timelineZoomIn", "时间轴与打轴", "放大时间轴视野", "=", "=", "=", ""),
    ("timelineZoomOut", "时间轴与打轴", "缩小时间轴视野", "-", "-", "-", ""),
    ("timelineFit", "时间轴与打轴", "时间轴缩放适应全曲", "\\", "\\", "\\", ""),

    # 字幕行与 ASS 图层编辑
    ("editRowText", "歌词与图层特效", "编辑当前句歌词文字", "F2", "Ctrl+E", "F2", "ctrlPF2"),
    ("prevRow", "歌词与图层特效", "选中上一句字幕", "Alt+Up", "Alt+Up", "Alt+Up", ""),
    ("nextRow", "歌词与图层特效", "选中下一句字幕", "Alt+Down", "Alt+Down", "Alt+Down", ""),
    ("prevRowQuick", "歌词与图层特效", "切换至上一句（副键）", "", "Z", "", "zxgKeys"),
    ("nextRowQuick", "歌词与图层特效", "切换至下一句（副键）", "", "X", "", "zxgKeys"),
    ("confirmNext", "歌词与图层特效", "确认当前句并跳至下一句", "Ctrl+Return", "Ctrl+Return", "Ctrl+Return", ""),
    ("confirmNextQuick", "歌词与图层特效", "确认提交并跳下一句（副键）", "", "G", "", "zxgKeys"),
    ("deleteSelected", "歌词与图层特效", "删除当前选中字幕句", "Delete", "Delete", "Delete", ""),
    ("layerUp", "歌词与图层特效", "ASS 图层上移一层（Layer +1）", "Ctrl+]", "Ctrl+]", "Ctrl+]", ""),
    ("layerDown", "歌词与图层特效", "ASS 图层下移一层（Layer -1）", "Ctrl+[", "Ctrl+[", "Ctrl+[", ""),
    ("toggleAssBar", "歌词与图层特效", "唤起 / 收起底部 ASS 快捷标签命令行", "Ctrl+K", "Ctrl+K", "Ctrl+K", ""),
    ("revealSplitTarget", "歌词与图层特效", "定位待切分文本目标", "Shift+F6", "Shift+F6", "Shift+F6", ""),

    # 视图、窗口与全局工程
    ("toggleFullWidth", "视图与全局工程", "切换四窗打轴 / 全宽特效工作台", "F4", "F4", "F4", ""),
    ("toggleFullWidthTilde", "视图与全局工程", "切换全宽工作台（副键）", "`", "`", "`", ""),
    ("toggleDetachedVideo", "视图与全局工程", "拆出 / 嵌回独立悬浮视频预览窗", "Ctrl+Shift+W", "Ctrl+Shift+W", "Ctrl+Shift+W", ""),
    ("commandPalette", "视图与全局工程", "打开全局快捷命令搜索面板", "Ctrl+P", "Ctrl+Shift+P", "Ctrl+P", "ctrlPF2"),
    ("openShortcutSettings", "视图与全局工程", "打开快捷键设置中心", "Ctrl+Alt+K", "Ctrl+Alt+K", "Ctrl+Alt+K", ""),
    ("saveProject", "视图与全局工程", "保存工程", "Ctrl+S", "Ctrl+S", "Ctrl+S", ""),
    ("saveProjectAlt", "视图与全局工程", "保存工程（副键）", "", "F2", "", "ctrlPF2"),
    ("saveProjectAs", "视图与全局工程", "工程另存为", "Ctrl+Shift+S", "Ctrl+Shift+S", "Ctrl+Shift+S", ""),
    ("openProject", "视图与全局工程", "打开工程", "Ctrl+O", "Ctrl+O", "Ctrl+O", ""),
    ("undoAction", "视图与全局工程", "撤销上一步", "Ctrl+Z", "Ctrl+Z", "Ctrl+Z", ""),
    ("redoAction", "视图与全局工程", "重做", "Ctrl+Shift+Z", "Ctrl+Y", "Ctrl+Shift+Z", ""),
)


def default_ui_preferences() -> dict[str, Any]:
    return {
        "previewQuality": "auto",
        "dragScopeMode": "global",
        "detachedAlwaysOnTop": True,
        "graphicsBackend": "auto",
        "shortcutBasePreset": "ae_pr",
        "shortcutConflicts": dict(DEFAULT_CONFLICTS),
        "shortcutOverrides": {},
    }


def sanitize_ui_preferences(raw: Any) -> dict[str, Any]:
    prefs = default_ui_preferences()
    if not isinstance(raw, dict):
        return prefs
    pq = str(raw.get("previewQuality") or "auto").strip().lower()
    if pq in ("auto", "hd", "720p", "540p"):
        prefs["previewQuality"] = pq
    ds = str(raw.get("dragScopeMode") or "global").strip().lower()
    if ds in ("global", "single", "auto"):
        prefs["dragScopeMode"] = ds
    if isinstance(raw.get("detachedAlwaysOnTop"), bool):
        prefs["detachedAlwaysOnTop"] = raw["detachedAlwaysOnTop"]
    gb = str(raw.get("graphicsBackend") or "auto").strip().lower()
    if gb in ("auto", "d3d11", "opengl", "software"):
        prefs["graphicsBackend"] = gb
    preset = str(raw.get("shortcutBasePreset") or "ae_pr").strip().lower()
    if preset in ("ae_pr", "aegisub", "classic"):
        prefs["shortcutBasePreset"] = preset
    raw_conf = raw.get("shortcutConflicts")
    if isinstance(raw_conf, dict):
        for g in CONFLICT_GROUPS:
            gid = g["id"]
            val = str(raw_conf.get(gid) or "ae_pr").strip().lower()
            if val in ("ae_pr", "aegisub"):
                prefs["shortcutConflicts"][gid] = val
    valid_actions = {row[0] for row in ACTION_DEFINITIONS}
    raw_ov = raw.get("shortcutOverrides")
    if isinstance(raw_ov, dict):
        cleaned_ov = {}
        for k, v in raw_ov.items():
            if k in valid_actions and isinstance(v, str) and len(v) <= 48 and "\n" not in v and "\r" not in v:
                cleaned_ov[k] = v.strip()
        prefs["shortcutOverrides"] = cleaned_ov
    return prefs


def _read_preferences_file(path: Path) -> dict[str, Any]:
    if path.is_file():
        return sanitize_ui_preferences(json.loads(path.read_text(encoding="utf-8-sig")))
    return default_ui_preferences()


def load_ui_preferences(storage_dir: Path) -> dict[str, Any]:
    try:
        path = confined_storage_file(storage_dir, PREFS_FILENAME)
        return _read_preferences_file(path)
    except Exception:
        return default_ui_preferences()


def update_ui_preferences(storage_dir: Path, patch: dict[str, Any]) -> dict[str, Any]:
    """Cross-process locked field-level merge write for ui-preferences.json.

    Preserves concurrently edited fields from other Lyria instances and raises
    storage/IO errors to callers instead of silently discarding them.
    """
    from lyricsync.project_document import _write_lock

    storage_dir.mkdir(parents=True, exist_ok=True)
    path = confined_storage_file(storage_dir, PREFS_FILENAME)
    with _write_lock(path):
        merged = _read_preferences_file(path)
        for k, v in (patch or {}).items():
            merged[k] = deepcopy(v)
        clean = sanitize_ui_preferences(merged)
        atomic_json(path, clean)
        return clean


def save_ui_preferences(storage_dir: Path, prefs: dict[str, Any]) -> dict[str, Any]:
    clean = sanitize_ui_preferences(prefs)
    from lyricsync.project_document import _write_lock

    storage_dir.mkdir(parents=True, exist_ok=True)
    path = confined_storage_file(storage_dir, PREFS_FILENAME)
    with _write_lock(path):
        atomic_json(path, clean)
    return clean


def _norm_seq(sequence: str) -> str:
    return str(sequence or "").strip().casefold()


def resolve_shortcuts(prefs: dict[str, Any]) -> dict[str, Any]:
    """Compute effective key sequences and structured metadata for QML."""
    clean = sanitize_ui_preferences(prefs)
    base_preset = clean["shortcutBasePreset"]
    conflicts = clean["shortcutConflicts"]
    overrides = clean["shortcutOverrides"]

    bindings: dict[str, str] = {}
    items: list[dict[str, Any]] = []

    for act_id, category, label, ae_key, aeg_key, cls_key, c_group in ACTION_DEFINITIONS:
        if base_preset == "classic" and not c_group:
            default_seq = cls_key
        elif c_group:
            side = conflicts.get(c_group, "ae_pr")
            default_seq = aeg_key if side == "aegisub" else (cls_key if base_preset == "classic" else ae_key)
        else:
            default_seq = aeg_key if base_preset == "aegisub" else (cls_key if base_preset == "classic" else ae_key)

        is_overridden = act_id in overrides
        effective_seq = overrides[act_id] if is_overridden else default_seq
        inactive_by_conflict = bool(c_group and not default_seq and not effective_seq and not is_overridden)
        bindings[act_id] = effective_seq
        items.append({
            "id": act_id,
            "category": category,
            "label": label,
            "sequence": effective_seq,
            "defaultSequence": default_seq,
            "isOverridden": is_overridden,
            "conflictGroup": c_group,
            "inactiveByConflict": inactive_by_conflict,
        })

    conflict_rows = []
    ae_count = 0
    aeg_count = 0
    for g in CONFLICT_GROUPS:
        side = conflicts.get(g["id"], "ae_pr")
        if side == "aegisub":
            aeg_count += 1
        else:
            ae_count += 1
        conflict_rows.append({**g, "side": side})

    audition = " / ".join(key for key in (bindings["auditionLine"], bindings["auditionLineAlt"]) if key)
    return {
        "basePreset": base_preset,
        "bindings": bindings,
        "auditionHint": (" · " + audition) if audition else "",
        "items": items,
        "conflictGroups": conflict_rows,
        "allAePr": aeg_count == 0,
        "allAegisub": ae_count == 0,
        "overrideCount": len(overrides),
        "inactiveCount": sum(1 for it in items if it["inactiveByConflict"]),
    }


def reconcile_override_conflicts(prefs: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Eliminate duplicate bindings after conflict-group toggles or single-key resets.

    Preserves active defaults cleanly and drops/clears stale user overrides or
    colliding custom assignments so Qt never sees ambiguous duplicate Shortcuts.
    """
    clean = sanitize_ui_preferences(prefs)
    overrides = dict(clean["shortcutOverrides"])
    resolved = resolve_shortcuts(clean)
    items_by_id = {it["id"]: it for it in resolved["items"]}
    notices: list[str] = []

    reserved_by_seq: dict[str, tuple[str, str]] = {}
    for rid, rlabel, rseq in RESERVED_SHORTCUTS:
        reserved_by_seq[_norm_seq(rseq)] = (rid, rlabel)

    # Track occupied sequences from non-overridden active defaults first
    occupied: dict[str, str] = {}
    for item in resolved["items"]:
        seq_norm = _norm_seq(item["sequence"])
        if not seq_norm or item["isOverridden"]:
            continue
        occupied.setdefault(seq_norm, item["label"])

    # Reconcile overrides against both built-in active defaults and fixed reserved keys
    for item in resolved["items"]:
        act_id = item["id"]
        if act_id not in overrides:
            continue
        seq_norm = _norm_seq(overrides[act_id])
        if not seq_norm:
            continue
        if seq_norm in reserved_by_seq:
            _, rlabel = reserved_by_seq[seq_norm]
            overrides.pop(act_id, None)
            def_norm = _norm_seq(item["defaultSequence"])
            if def_norm and (def_norm in occupied or def_norm in reserved_by_seq):
                overrides[act_id] = ""
            notices.append(f"「{item['label']}」与「{rlabel}」重键，已自动解除冲突")
            continue
        if seq_norm in occupied:
            other_label = occupied[seq_norm]
            overrides.pop(act_id, None)
            def_norm = _norm_seq(item["defaultSequence"])
            if def_norm and (def_norm in occupied or def_norm in reserved_by_seq):
                overrides[act_id] = ""
            else:
                if def_norm:
                    occupied[def_norm] = item["label"]
            notices.append(f"「{item['label']}」的自定义按键与「{other_label}」冲突，已自动恢复避让")
            continue
        occupied[seq_norm] = item["label"]

    clean["shortcutOverrides"] = overrides
    return clean, notices


def find_binding_conflicts(prefs: dict[str, Any], target_action: str, sequence: str) -> list[dict[str, str]]:
    seq_norm = _norm_seq(sequence)
    if not seq_norm:
        return []
    resolved = resolve_shortcuts(prefs)
    hits = []
    for item in resolved["items"]:
        if item["id"] != target_action and _norm_seq(item["sequence"]) == seq_norm:
            hits.append({"id": item["id"], "label": item["label"], "sequence": item["sequence"]})
    for rid, rlabel, rseq in RESERVED_SHORTCUTS:
        if rid != target_action and _norm_seq(rseq) == seq_norm:
            hits.append({"id": rid, "label": rlabel, "sequence": rseq})
    return hits
