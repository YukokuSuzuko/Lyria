"""Qt-free ASS effect presets, lossless tag edits, and project glow layers."""
from __future__ import annotations

from copy import deepcopy
import math
import re
from typing import Any
import unicodedata
from uuid import uuid4

from .ass_styles import rgba_to_ass_color
from .editing import mapping_text
from .graphemes import character_gaps
from .model import Mapping, Project, valid_time

GLOW_EFFECT_PREFIX: str = "lyria-glow"
FX_CATEGORIES: tuple[str, ...] = ("glow", "grad", "fad", "trans", "clip", "svg")


FX_PRESET_CATALOG: list[dict[str, Any]] = [
    # Glow = an opaque, blurred duplicate below the sharp foreground.
    {
        "id": "glow_moonlit_lilac", "category": "glow", "name": "月色柔和光晕",
        "badge": "L0+L1 双层", "description": "月紫色实心字底柔化散光，上层白字无黑边。",
        "params": {"blur": 10.0, "bord": 0.0, "glow_color": "#B58CFF", "glow_alpha": 0,
                   "top_color": "#FFFFFF", "strip_top_outline": True, "offset_x": 0.0, "offset_y": 0.0},
    },
    {
        "id": "glow_neon_drop", "category": "glow", "name": "斜向偏移投影光",
        "badge": "Δ(+3,+4)", "description": "冰蓝色实心光底向右下偏移，衬托清晰的主字。",
        "params": {"blur": 9.0, "bord": 0.0, "glow_color": "#67C6FF", "glow_alpha": 0,
                   "top_color": "#FFFFFF", "strip_top_outline": True, "offset_x": 3.0, "offset_y": 4.0},
    },
    {
        "id": "glow_warm_gold", "category": "glow", "name": "暖金舞台边缘光",
        "badge": "柔金晕", "description": "暖金字芯配同色细边，柔化成向下微移的舞台光晕。",
        "params": {"blur": 11.0, "bord": 1.5, "glow_color": "#FFC96B", "glow_alpha": 0,
                   "top_color": "#FFFFFF", "strip_top_outline": True, "offset_x": 0.0, "offset_y": 1.0},
    },
    *(
        {"id": key, "category": "grad", "name": name, "badge": badge, "description": desc,
         "params": {"start_color": start, "end_color": end, "grad_mode": mode,
                    **({"t1_ms": 0, "t2_ms": 550} if mode == "time" else {})}}
        for key, name, badge, desc, start, end, mode in (
            ("grad_sakura_lilac", "樱粉 → 月紫", "逐字渐变", "从樱花粉逐字过渡到月光紫。",
             "#FF9EC4", "#B58CFF", "char_1c"),
            ("grad_sky_cloud", "晴空冰蓝 → 云白", "逐字渐变", "把清透的蓝天渐渐染成云朵的白色。",
             "#58C4FF", "#FFFFFF", "char_1c"),
            ("grad_ocean_amethyst", "深海琉璃 → 星夜紫", "逐字渐变", "从海水的青蓝过渡至深紫星夜。",
             "#3FD2FF", "#8F6BFF", "char_1c"),
            ("grad_mint_breeze", "薄荷青 → 晴风蓝", "逐字渐变", "薄荷绿和晴空蓝衔接，适合轻快的歌词。",
             "#6EF3C5", "#4CA8FF", "char_1c"),
            ("grad_sunrise_amber", "晨曦金 → 珊瑚", "逐字渐变", "把日出金光渐渐融进珊瑚粉。",
             "#FFE082", "#FF7E8A", "char_1c"),
            ("grad_champagne_gold", "香槟白 → 鎏金琥珀", "逐字渐变", "香槟色的字芯逐字加深成琥珀金。",
             "#FFF7DC", "#FFB938", "char_1c"),
            ("grad_cyber_magenta", "赛博青 → 电光玫红", "逐字渐变", "用明亮青色与玫红色勾出电子乐质感。",
             "#00E5FF", "#FF3E9D", "char_1c"),
            ("grad_crimson_twilight", "绯红赤焰 → 暗夜紫", "逐字渐变", "让绯红火光逐渐隐入暮紫。",
             "#FF5263", "#7C4DFF", "char_1c"),
            ("grad_neon_outline", "紫青霓虹描边", "逐字描边", "只给描边染上紫青渐变，保留原有字芯颜色。",
             "#B58CFF", "#56D4FF", "char_3c"),
            ("grad_time_flash", "入场瞬变染色", "时间渐变", "前 550 毫秒从亮白渐变为淡紫，不拆分文字。",
             "#FFFFFF", "#C5A8FF", "time"),
        )
    ),
    # 3. Fade
    {
        'id': 'fad_soft_standard',
        'category': 'fad',
        'name': '柔和抒情淡入淡出',
        'badge': '200 / 200ms',
        'description': 'MV 歌词最通用的温和淡入淡出节奏。',
        'params': {'fade_in_ms': 200, 'fade_out_ms': 200},
    },
    {
        'id': 'fad_snappy',
        'category': 'fad',
        'name': '快节奏轻闪切入',
        'badge': '90 / 120ms',
        'description': '适合疾走感日系曲/说唱的利落淡出。',
        'params': {'fade_in_ms': 90, 'fade_out_ms': 120},
    },
    {
        'id': 'fad_dreamy_long',
        'category': 'fad',
        'name': '长余韵慢消散',
        'badge': '320 / 480ms',
        'description': '副歌尾句或片尾字幕的缓慢空气感淡出。',
        'params': {'fade_in_ms': 320, 'fade_out_ms': 480},
    },
    # 4. Transform & 3D perspective
    {
        'id': 'trans_float_up',
        'category': 'trans',
        'name': '轻微上浮入场',
        'badge': '\\move 控点',
        'description': '从基准位置下方 24px 轻盈滑入到位。',
        'params': {'move_dx': 0.0, 'move_dy_start': 24.0, 'move_dy_end': 0.0, 'frz': 0.0},
    },
    {
        'id': 'trans_tilt_badge',
        'category': 'trans',
        'name': '看板微倾角 (+6°)',
        'badge': '\\frz6',
        'description': '适合屏幕注释/花字标注的俏皮微倾斜。',
        'params': {'frz': 6.0, 'fax': 0.05},
    },
    {
        'id': 'trans_3d_perspective',
        'category': 'trans',
        'name': '3D 纵深俯仰透视',
        'badge': '\\frx18\\fry-12',
        'description': '配合 \\org 灭点控点做出屏幕透视贴合效果。',
        'params': {'frx': 18.0, 'fry': -12.0, 'frz': -2.0},
    },
    # 5. Clip / Mask
    {
        'id': 'clip_center_window',
        'category': 'clip',
        'name': '底部居中裁剪窗',
        'badge': '\\clip',
        'description': '仅在指定矩形窗口内显示字幕，用于遮挡或扫光配合。',
        'params': {'x1': 360.0, 'y1': 720.0, 'x2': 1560.0, 'y2': 1020.0, 'inverse': False},
    },
    {
        'id': 'clip_inverse_hole',
        'category': 'clip',
        'name': '反选镂空挖洞',
        'badge': '\\iclip',
        'description': '矩形区域内部透明镂空，用于避开画面 Logo 或人物面部。',
        'params': {'x1': 760.0, 'y1': 760.0, 'x2': 1160.0, 'y2': 960.0, 'inverse': True},
    },
    {
        'id': 'clip_lyric_reveal',
        'category': 'clip',
        'name': '歌词局部揭示窗',
        'badge': '\\clip',
        'description': '通过窄幅矩形窗口显示歌词，可于逐句揭示时保留画面主体。',
        'params': {'x1': 320.0, 'y1': 760.0, 'x2': 1260.0, 'y2': 1000.0, 'inverse': False},
    },
]


def get_fx_presets(category: str = "all") -> list[dict[str, Any]]:
    if category != "all" and category not in FX_CATEGORIES:
        raise ValueError(f"未知特效分类：{category}")
    return deepcopy([row for row in FX_PRESET_CATALOG if category == "all" or row["category"] == category])


def _number(value: float, label: str, minimum: float = -math.inf, maximum: float = math.inf) -> float:
    try:
        good = type(value) in (int, float) and math.isfinite(value) and minimum <= value <= maximum
    except OverflowError:
        good = False
    if not good:
        raise ValueError(f"{label}数值无效或超出范围。")
    return float(value)


def _integer(value: int, label: str, minimum: int = 0, maximum: int | float = math.inf) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{label}整数无效或超出范围。")
    return value


def _fmt(value: float) -> str:
    number = f"{_number(value, 'ASS 参数'):.6f}".rstrip("0").rstrip(".")
    return "0" if number == "-0" else number


def _block(tags: list[str]) -> str:
    return "{" + "".join(tags) + "}" if tags else ""


def _bgr(color: str) -> str:
    return "&H" + rgba_to_ass_color(color, 0)[4:] + "&"


def _inside(text: str) -> str:
    trimmed = text.strip()
    return trimmed[1:-1] if trimmed.startswith("{") and trimmed.endswith("}") else trimmed


def _split(text: str) -> list[str]:
    """Split one ASS block at top-level backslashes; retain text and whitespace."""
    if not text:
        return []
    starts = [0]
    depth = 0
    for index, char in enumerate(text):
        if char == "\\" and not depth and index:
            starts.append(index)
        elif char == "(":
            depth += 1
        elif char == ")" and depth:
            depth -= 1
    return [text[start:end] for start, end in zip(starts, [*starts[1:], len(text)])]


def _name(tag: str) -> str:
    match = re.match(r"\\([1-4]?[A-Za-z]+)", tag)
    if not match:
        return ""
    name = match[1].casefold()
    return "1c" if name == "c" else name


def merge_override_tags(existing_prefix: str, updates: dict[str, str | None]) -> str:
    replacements: dict[str, str | None] = {}
    for name, value in updates.items():
        key = name.lstrip("\\").casefold()
        key = "1c" if key == "c" else key
        if value is None or not value.strip():
            replacements[key] = None
            continue
        value = _inside(value)
        if not value.startswith("\\"):
            candidate = "\\" + value
            value = candidate if _name(candidate) == key else "\\" + key + value
        replacements[key] = value

    output: list[str] = []
    used: set[str] = set()
    for token in _split(_inside(existing_prefix)):
        key = _name(token)
        if key not in replacements:
            output.append(token)
        elif key not in used:
            replacement = replacements[key]
            if replacement:
                trailing = token[len(token.rstrip()):]
                output.append(replacement + trailing)
            used.add(key)
    output.extend(value for key, value in replacements.items() if value and key not in used)
    return _block(output) if any(item.strip() for item in output) else ""


def is_glow_effect(effect: str) -> bool:
    return str(effect or "").startswith(GLOW_EFFECT_PREFIX)


def glow_parent_id(effect: str) -> str:
    raw = str(effect or "")
    prefix = GLOW_EFFECT_PREFIX + ":"
    return raw[len(prefix):] if raw.startswith(prefix) else ""


def build_glow_prefix_tags(
    *, blur: float = 10.0, bord: float = 0.0, glow_color: str = "#B58CFF",
    glow_alpha: int = 0, primary_alpha: int = 0, primary_color: str | None = None,
    extra_tags: str = "",
) -> str:
    _number(blur, "模糊度", 0, 100)
    _number(bord, "描边厚度", 0, 100)
    _integer(glow_alpha, "描边透明度", 0, 255)
    _integer(primary_alpha, "主色透明度", 0, 255)
    extras = _inside(extra_tags)
    tags = [
        fr"\blur{_fmt(blur)}", fr"\bord{_fmt(bord)}",
        fr"\1c{_bgr(glow_color if primary_color is None else primary_color)}", fr"\3c{_bgr(glow_color)}",
        fr"\1a&H{primary_alpha:02X}&", fr"\3a&H{glow_alpha:02X}&", r"\shad0",
    ]
    if extras:
        tags.append(extras if extras.startswith("\\") else "\\" + extras)
    return _block(tags)


def _check_scope(scope: str) -> None:
    if scope not in ("selected", "cue_ids", "all"):
        raise ValueError("无效的作用范围。")


def _cue_effect(effects: dict, cue_id: str) -> dict:
    entry = effects.get(cue_id)
    return entry if isinstance(entry, dict) else {}


def _root_parent_id(cue_id: str, effects: dict, rows: dict[str, Mapping]) -> str:
    """Follow live mappings only; a dangling, unmarked or cyclic glow is not a primary."""
    visited: set[str] = set()
    while cue_id in rows and cue_id not in visited:
        effect = _cue_effect(effects, cue_id).get("effect", "")
        if not is_glow_effect(effect):
            return "" if cue_id.startswith("glow-") else cue_id
        visited.add(cue_id)
        cue_id = glow_parent_id(effect)
    return ""


_TOP_STATE = "_glow_top_state"


def _restore_glow_top(entry: dict, state: dict) -> None:
    """Undo just our foreground edits. User changes made while glowing take precedence."""
    if (not isinstance(state, dict) or not isinstance(state.get("before"), dict)
            or not isinstance(state.get("tags"), dict) or "layer" not in state or "after_prefix" not in state):
        return
    before = state["before"]
    if entry.get("layer") == state["layer"]:
        if "layer" in before:
            entry["layer"] = before["layer"]
        else:
            entry.pop("layer", None)
    if not state["tags"]:
        return
    prefix = entry.get("prefix_tags", "")
    if prefix == state["after_prefix"]:
        if "prefix_tags" in before:
            entry["prefix_tags"] = before["prefix_tags"]
        else:
            entry.pop("prefix_tags", None)
        return
    # A drag, fade, or UI edit may have changed some other part of the prefix.
    # Revert a channel only if it still has the value installed by this glow.
    previous_tokens = _split(_inside(before.get("prefix_tags") or ""))
    current_tokens = _split(_inside(prefix or ""))
    restore = {}
    for key, applied in state["tags"].items():
        current = [t.strip() for t in current_tokens if _name(t) == key]
        if current == [applied]:
            restore[key] = "".join(t for t in previous_tokens if _name(t) == key) or None
    if restore:
        restored = merge_override_tags(prefix, restore)
        if restored or "prefix_tags" in before:
            entry["prefix_tags"] = restored
        else:
            entry.pop("prefix_tags", None)


_GLOW_LINE_GLOBAL_FAMILIES = {
    "pos": "motion",
    "move": "motion",
    "an": "alignment",
    "a": "alignment",
    "org": "org",
    "fad": "fade",
    "fade": "fade",
    "clip": "clip",
    "iclip": "clip",
}
_GLOW_SPATIAL_TAGS = frozenset({"frx", "fry", "frz", "fax", "fay", "fscx", "fscy"})


def _glow_anchor_tags(prefix: str, text: str) -> str:
    """Mirror line-level motion/alignment/fade/clip and leading spatial transforms onto the glow underlay."""
    anchors: dict[str, str] = {}
    for token in _split(_inside(prefix)):
        t = token.strip()
        name = _name(t)
        if name in _GLOW_LINE_GLOBAL_FAMILIES:
            anchors.setdefault(_GLOW_LINE_GLOBAL_FAMILIES[name], t)
        elif name in _GLOW_SPATIAL_TAGS:
            anchors.setdefault(name, t)
    leading = True
    cursor = 0
    drawing = False
    for match in _OVERRIDE.finditer(text):
        if text[cursor:match.start()].strip():
            leading = False
        cursor = match.end()
        block = match[0]
        if not block.startswith("{"):
            leading = False
            continue
        for token in _split(_inside(block)):
            t = token.strip()
            drawing = _drawing_after(t, drawing)
            if drawing:
                leading = False
                continue
            name = _name(t)
            if name in _GLOW_LINE_GLOBAL_FAMILIES:
                anchors.setdefault(_GLOW_LINE_GLOBAL_FAMILIES[name], t)
            elif leading and name in _GLOW_SPATIAL_TAGS:
                anchors.setdefault(name, t)
    return "".join(anchors.values())


def apply_glow_layers(
    project: Project, *, target_ids: list[str] | None = None, scope: str = "selected",
    blur: float = 10.0, bord: float = 0.0, glow_color: str = "#B58CFF",
    glow_alpha: int = 0, offset_x: float = 0.0, offset_y: float = 0.0,
    top_color: str | None = None, strip_top_outline: bool = True,
    base_layer: int = 0, top_layer: int = 1, stack: bool = False,
) -> dict[str, Any]:
    _check_scope(scope)
    x = round(_number(offset_x, "横向偏移", -4000, 4000), 2)
    y = round(_number(offset_y, "纵向偏移", -4000, 4000), 2)
    _integer(base_layer, "底层编号", 0, 999)
    _integer(top_layer, "主层编号", 0, 999)
    tags = build_glow_prefix_tags(blur=blur, bord=bord, glow_color=glow_color, glow_alpha=glow_alpha)
    top_bgr = _bgr(top_color) if top_color else None
    if type(strip_top_outline) is not bool:
        raise ValueError("主层去描边必须为布尔值。")
    if type(stack) is not bool:
        raise ValueError("叠加新层参数必须为布尔值。")

    effects = dict(project.settings.get("cue_ass_effects") or {})
    rows = {row.id: row for row in project.mappings}
    lookup = {item.id: item.text for item in project.translations}
    if scope == "all":
        parent_ids = [
            row.id for row in rows.values()
            if _root_parent_id(row.id, effects, rows) == row.id
            and not row.ignored and (valid_time(row.start, row.end) or mapping_text(project, row, lookup).strip())
        ]
    else:
        parent_ids = []
        seen = set()
        for cue_id in target_ids or []:
            if cue_id not in rows:
                raise ValueError(f"未找到字幕句：{cue_id}")
            parent_id = _root_parent_id(cue_id, effects, rows)
            if parent_id in rows and parent_id not in seen:
                parent_ids.append(parent_id)
                seen.add(parent_id)
    if not parent_ids:
        raise ValueError("没有可应用发光层的有效主句。")

    locked = set(project.settings.get("manual_locked_ids") or [])
    if locked.intersection(parent_ids):
        raise ValueError("目标中包含已锁定句，请先解锁后再应用发光字。")

    existing: dict[str, Mapping] = {}
    for row in rows.values():
        parent_id = glow_parent_id(_cue_effect(effects, row.id).get("effect", ""))
        if parent_id and parent_id != row.id:
            existing.setdefault(parent_id, row)

    created: list[str] = []
    updated: list[str] = []
    for parent_id in parent_ids:
        parent = rows[parent_id]
        text = mapping_text(project, parent, lookup)
        existing_row = existing.get(parent_id)
        row = None if stack else existing_row
        child_effect = _cue_effect(effects, row.id).copy() if row is not None else {}
        effect = _cue_effect(effects, parent_id).copy()
        prev_state = (_cue_effect(effects, existing_row.id).get(_TOP_STATE)
                      if (stack and existing_row is not None) else child_effect.get(_TOP_STATE))
        if prev_state:
            _restore_glow_top(effect, prev_state)
        original = {k: effect[k] for k in ("layer", "prefix_tags") if k in effect}
        changes = {"bord": r"\bord0", "shad": r"\shad0"} if strip_top_outline else {}
        if top_bgr and strip_char_gradient_tags(text, target="1c") == text:
            changes["1c"] = fr"\1c{top_bgr}"
        if changes:
            effect["prefix_tags"] = merge_override_tags(effect.get("prefix_tags") or "", changes)
        effect["layer"] = top_layer
        effects[parent_id] = effect
        top_state = {"before": original, "after_prefix": effect.get("prefix_tags", ""),
                     "layer": top_layer, "tags": changes}

        properties = dict(
            translation_ids=[], lyric_ids=[], text_segments=[], start=parent.start, end=parent.end,
            text_override=build_glow_underlay_text(text),
            text_role=parent.text_role, confirmed=parent.confirmed, ignored=parent.ignored, human_edited=True,
            speaker_id=parent.speaker_id, speaker_name=parent.speaker_name,
            speaker_style=deepcopy(parent.speaker_style), style_id=parent.style_id,
            style_overrides=deepcopy(parent.style_overrides),
        )
        if row is None:
            cue_id = "glow-" + uuid4().hex[:12]
            while cue_id in rows or cue_id in effects:
                cue_id = "glow-" + uuid4().hex[:12]
            row = Mapping(id=cue_id, locked=False, lineage_ids=[parent_id], reasons=["发光底层"], **properties)
            project.mappings.insert(project.mappings.index(parent), row)
            rows[cue_id] = row
            existing.setdefault(parent_id, row)
            created.append(cue_id)
        else:
            for key, value in properties.items():
                setattr(row, key, value)
            updated.append(row.id)
        anchors = _glow_anchor_tags(effect.get("prefix_tags") or "", text)
        child_effect.update(layer=base_layer, prefix_tags=_block([_inside(tags), anchors]),
                            effect=f"{GLOW_EFFECT_PREFIX}:{parent_id}", offset_x=x, offset_y=y)
        child_effect[_TOP_STATE] = top_state
        effects[row.id] = child_effect
    project.settings["cue_ass_effects"] = effects
    return {"created_glow_ids": created, "updated_glow_ids": updated, "parent_ids": parent_ids}


def clear_glow_layers(
    project: Project, *, target_ids: list[str] | None = None, scope: str = "all",
) -> dict[str, Any]:
    _check_scope(scope)
    effects = dict(project.settings.get("cue_ass_effects") or {})
    rows = {row.id: row for row in project.mappings}
    targets = {_root_parent_id(cue_id, effects, rows) for cue_id in target_ids or []}
    touched: dict[str, dict | None] = {}
    remove: set[str] = set()
    for cue_id, entry in effects.items():
        if not isinstance(entry, dict):
            continue
        direct_parent = glow_parent_id(entry.get("effect", ""))
        root_parent = _root_parent_id(cue_id, effects, rows)
        if direct_parent and (scope == "all" or root_parent and root_parent in targets):
            remove.add(cue_id)
            if root_parent:
                if root_parent not in touched or direct_parent == root_parent:
                    touched[root_parent] = entry.get(_TOP_STATE)
    if not remove:
        return {"removed_ids": []}

    removed = [row.id for row in project.mappings if row.id in remove]
    if removed:
        project.mappings = [row for row in project.mappings if row.id not in remove]
    if "manual_locked_ids" in project.settings:
        project.settings["manual_locked_ids"] = [
            cue_id for cue_id in project.settings["manual_locked_ids"] if cue_id not in remove
        ]
    for cue_id in remove:
        effects.pop(cue_id, None)
    for parent_id, state in touched.items():
        entry = _cue_effect(effects, parent_id).copy()
        if state:
            _restore_glow_top(entry, state)
            if entry:
                effects[parent_id] = entry
            else:
                effects.pop(parent_id, None)
        elif entry == {"layer": 1}:  # legacy effects have no reversible foreground edits
            effects.pop(parent_id, None)
    project.settings["cue_ass_effects"] = effects
    return {"removed_ids": removed}


# The application helper implements full UAX #29. Its legacy version loads
# optional regex lazily, so maintain a dependency-free fallback for standalone use.
def _character_gaps(text: str) -> list[int]:
    try:
        return character_gaps(text)
    except ModuleNotFoundError as error:
        if error.name != "regex":
            raise
    if any(0xD800 <= ord(char) <= 0xDFFF for char in text):
        raise ValueError("文本包含损坏的字符编码")
    gaps = [0]
    regional_run = 0
    prev = ""
    for index, char in enumerate(text):
        point = ord(char)
        regional = 0x1F1E6 <= point <= 0x1F1FF
        extend = (
            unicodedata.category(char).startswith("M")
            or char in ("\u200c", "\u200d")
            or 0x1F3FB <= point <= 0x1F3FF
            or 0xE0020 <= point <= 0xE007F
        )
        joining = (
            extend or prev == "\u200d" or prev == "\r" and char == "\n"
            or regional and regional_run % 2
            or prev and unicodedata.combining(prev) == 9
        )
        if index and not joining:
            gaps.append(index)
        regional_run = regional_run + 1 if regional else 0
        prev = char
    if text:
        gaps.append(len(text))
    return gaps


_OVERRIDE = re.compile(r"\{[ \t]*\\[^{}\r\n]*\}|\\[Nnh{}\\]|\r\n|[\r\n]")
_DRAW_MODE = re.compile(r"\\p\s*([0-9]+)\s*\Z", re.IGNORECASE)
_DRAW_BASELINE = re.compile(r"\\pbo\s*[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)\s*\Z", re.IGNORECASE)
_INLINE_COLOR = re.compile(r"\\[13]?c\s*&H[0-9A-F]{1,8}(?![0-9A-F])&?", re.IGNORECASE)
_BLOCK_PATTERN = re.compile(r"\{([^{}]*)\}")
_DECIMAL = re.compile(r"[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")
_INT = re.compile(r"[0-9]+")


def _gradient_target(target: str) -> None:
    if target not in ("1c", "3c"):
        raise ValueError("渐变目标标签仅支持 1c 或 3c。")


def _drawing_after(tag: str, drawing: bool) -> bool:
    match = _DRAW_MODE.fullmatch(tag)
    return bool(match[1].lstrip("0")) if match else drawing


def strip_char_gradient_tags(text: str, *, target: str | None = None) -> str:
    """Remove direct ASS colour swatches without touching transforms or vector artwork."""
    if target is not None:
        _gradient_target(target)
    drawing = False

    def strip_block(match: re.Match[str]) -> str:
        nonlocal drawing
        block = match[0]
        if not block.startswith("{"):
            return block
        parts = _split(block[1:-1])
        ends_in_drawing = drawing
        for tag in parts:
            ends_in_drawing = _drawing_after(tag, ends_in_drawing)
        # A colour before the opening \p1 in the same block colours the drawing,
        # too. After a closing \p0 a direct colour is again a text swatch.
        kept = []
        changed = False
        for tag in parts:
            drawing = _drawing_after(tag, drawing)
            color = None if drawing or ends_in_drawing else _INLINE_COLOR.match(tag)
            if color and (target is None or _name(tag) == target):
                kept.append(tag[color.end():])
                changed = True
            else:
                kept.append(tag)
        inner = "".join(kept)
        return block if not changed else "{" + inner + "}" if inner.strip() else ""

    return _OVERRIDE.sub(strip_block, text)


def build_glow_underlay_text(text: str) -> str:
    """Keep the glyphs, ASS escapes, and vector geometry, never its independent paint.

    In particular, the inline-icon terminator contains a style reset. Copying
    that reset would turn the rest of a coloured, blurred underlay back into
    ordinary foreground text. Geometry needs only drawing mode and baseline.
    """
    baseline_changed = False

    def geometry_only(match: re.Match[str]) -> str:
        nonlocal baseline_changed
        block = match[0]
        if not block.startswith("{"):
            return block
        kept = []
        for tag in _split(block[1:-1]):
            if _DRAW_MODE.fullmatch(tag):
                kept.append(tag)
            elif _DRAW_BASELINE.fullmatch(tag):
                kept.append(tag)
                baseline_changed = True
            elif tag.startswith(r"\r") and baseline_changed:
                kept.append(r"\pbo0")
                baseline_changed = False
        return _block(kept)

    return _OVERRIDE.sub(geometry_only, text)


def _rgb(color: str) -> tuple[int, int, int]:
    bgr = _bgr(color)
    return int(bgr[6:8], 16), int(bgr[4:6], 16), int(bgr[2:4], 16)


def _interpolate(start: tuple[int, int, int], end: tuple[int, int, int], fraction: float) -> str:
    return "#" + "".join(f"{round(a + (b - a) * fraction):02X}" for a, b in zip(start, end))


def _top_tags(text: str):
    blocks = _BLOCK_PATTERN.findall(text)
    for block in blocks or [_inside(text)]:
        for tag in _split(block):
            match = re.match(r"\\([1-4]?[A-Za-z]+)(.*)", tag, re.DOTALL)
            if match:
                yield _name(tag), match[2].strip()


def build_char_gradient_text(text: str, start_color: str, end_color: str, *, target: str = "1c") -> str:
    _gradient_target(target)
    text = strip_char_gradient_tags(text, target=target)
    start, end = _rgb(start_color), _rgb(end_color)
    tokens: list[tuple[bool, str]] = []
    drawing = False

    def add_text(piece: str) -> None:
        if not piece:
            return
        if drawing:
            tokens.append((False, piece))
            return
        gaps = _character_gaps(piece)
        for lo, hi in zip(gaps, gaps[1:]):
            cluster = piece[lo:hi]
            tokens.append((not cluster.isspace(), cluster))

    offset = 0
    for match in _OVERRIDE.finditer(text):
        add_text(text[offset:match.start()])
        special = match[0]
        if special.startswith("{"):
            for tag in _split(special[1:-1]):
                drawing = _drawing_after(tag, drawing)
        is_visible_escape = special in ("\\{", "\\}", "\\\\") and not drawing
        tokens.append((is_visible_escape, special))
        offset = match.end()
    add_text(text[offset:])

    total = sum(visible for visible, _ in tokens)
    output: list[str] = []
    position = 0
    for visible, token in tokens:
        if visible:
            color = _interpolate(start, end, position / max(1, total - 1))
            output.append(f"{{\\{target}{_bgr(color)}}}")
            position += 1
        output.append(token)
    return "".join(output)


def _check_times(first: int, last: int) -> tuple[int, int]:
    first = _integer(first, "开始时间")
    last = _integer(last, "结束时间")
    if last < first:
        raise ValueError("结束时间不能早于开始时间。")
    return first, last


def replace_time_gradient(prefix: str, replacement: str = "") -> str:
    """Edit color channels inside each transform without replacing the transform."""
    targets = {"1c"} if replacement else {"1c", "3c"}

    def color(tag):
        return _name(tag) in targets and _INLINE_COLOR.fullmatch(tag.rstrip())

    kept = []
    for tag in _split(_inside(prefix or "")):
        if color(tag):
            continue
        # Keep the optional time span, acceleration and nested parentheses
        # (e.g. rectangular clips) exactly where the author put them.
        transform = re.fullmatch(r"(\\t\s*\([^\\()]*)(\\.*)(\)\s*)", tag, re.I | re.S)
        if not transform:
            kept.append(tag)
            continue
        head, body, tail = transform.groups()
        rest = "".join(item for item in _split(body) if not color(item))
        if rest.strip():
            kept.append(head + rest + tail)
    if replacement:
        kept.append(_inside(replacement))
    return _block(kept) if "".join(kept).strip() else ""


def build_time_gradient_tag(
    start_color: str, end_color: str, *, t1_ms: int = 0, t2_ms: int = 600, target: str = "1c",
) -> str:
    _gradient_target(target)
    t1, t2 = _check_times(t1_ms, t2_ms)
    return f"{{\\{target}{_bgr(start_color)}\\t({t1},{t2},\\{target}{_bgr(end_color)})}}"


def build_vertical_clip_bands(
    y_top: int, y_bottom: int, start_color: str, end_color: str, *,
    bands: int = 4, x_left: int = 0, x_right: int = 1920,
) -> list[dict[str, Any]]:
    if any(type(value) is not int for value in (y_top, y_bottom, x_left, x_right)):
        raise ValueError("渐变裁剪边界须使用整数像素。")
    top, bottom = sorted((y_top, y_bottom))
    left, right = sorted((x_left, x_right))
    _integer(bands, "渐变分带数量", 1, bottom - top)
    if left == right:
        raise ValueError("渐变裁剪宽度必须大于零。")
    start, end = _rgb(start_color), _rgb(end_color)
    height = bottom - top
    result = []
    for index in range(bands):
        rect = (left, top + index * height // bands, right, top + (index + 1) * height // bands)
        color = _interpolate(start, end, index / max(1, bands - 1))
        result.append({
            "band_index": index,
            "layer_offset": index,
            "clip": rect,
            "color": color,
            "prefix_tags": merge_override_tags(build_clip_tag(*rect), {"1c": f"\\1c{_bgr(color)}"}),
        })
    return result


def build_fad_tag(fade_in_ms: int = 200, fade_out_ms: int = 200) -> str:
    fade_in = _integer(fade_in_ms, "淡入时间")
    fade_out = _integer(fade_out_ms, "淡出时间")
    return f"{{\\fad({fade_in},{fade_out})}}"


def _arguments(payload: str) -> list[str] | None:
    if payload.startswith("(") and payload.endswith(")"):
        return [item.strip() for item in payload[1:-1].split(",")]
    return None


def parse_fad_tag(tags: str) -> tuple[int, int] | None:
    for name, payload in _top_tags(tags):
        items = _arguments(payload)
        if name == "fad" and items and len(items) == 2 and all(_INT.fullmatch(item) for item in items):
            return int(items[0]), int(items[1])
    return None


def build_fade_complex_tag(a1: int, a2: int, a3: int, t1: int, t2: int, t3: int, t4: int) -> str:
    for alpha in (a1, a2, a3):
        _integer(alpha, "淡入淡出透明度", 0, 255)
    _check_times(t1, t2)
    _check_times(t2, t3)
    _check_times(t3, t4)
    return f"{{\\fade({a1},{a2},{a3},{t1},{t2},{t3},{t4})}}"


_TRANSFORM_NUMBERS = ("frx", "fry", "frz", "fax", "fay", "fscx", "fscy")


def _tuple_tag(name: str, args: tuple) -> str:
    return "\\" + name + "(" + ",".join(_fmt(value) for value in args) + ")"


def _coordinate_tuple(args: tuple, size: int, label: str) -> tuple:
    if not isinstance(args, (tuple, list)) or len(args) != size:
        raise ValueError(f"{label}需要 {size} 个数值。")
    return tuple(_number(value, label) for value in args)


def build_transform_tags(
    *, pos: tuple[float, float] | None = None,
    move: tuple[float, float, float, float] | tuple[float, float, float, float, int, int] | None = None,
    org: tuple[float, float] | None = None, frx: float | None = None, fry: float | None = None,
    frz: float | None = None, fax: float | None = None, fay: float | None = None,
    fscx: float | None = None, fscy: float | None = None, an: int | None = None,
) -> str:
    tags: list[str] = []
    if an is not None:
        tags.append(f"\\an{_integer(an, '对齐', 1, 9)}")
    if pos is not None:
        tags.append(_tuple_tag("pos", _coordinate_tuple(pos, 2, "位置")))
    if move is not None:
        if not isinstance(move, (tuple, list)) or len(move) not in (4, 6):
            raise ValueError("位移动画必须有 4 或 6 个数值。")
        coordinates = _coordinate_tuple(move[:4], 4, "位移坐标")
        times = _check_times(move[4], move[5]) if len(move) == 6 else ()
        tags.append(_tuple_tag("move", coordinates + times))
    if org is not None:
        tags.append(_tuple_tag("org", _coordinate_tuple(org, 2, "原点")))
    for key, value in zip(_TRANSFORM_NUMBERS, (frx, fry, frz, fax, fay, fscx, fscy)):
        if value is not None:
            tags.append("\\" + key + _fmt(value))
    return _block(tags)


def _decimal(value: str) -> float | None:
    if _DECIMAL.fullmatch(value):
        result = float(value)
        return result if math.isfinite(result) else None
    return None


def _decimals(tokens: list[str]) -> tuple[float, ...] | None:
    values = tuple(_decimal(token) for token in tokens)
    return values if all(value is not None for value in values) else None


def parse_transform_tags(tags: str) -> dict[str, Any]:
    parsed: dict[str, Any] = {}
    for name, payload in _top_tags(tags):
        if name == "an" and len(payload) == 1 and payload in "123456789":
            parsed[name] = int(payload)
        elif name in _TRANSFORM_NUMBERS:
            value = _decimal(payload)
            if value is not None:
                parsed[name] = value
        elif name in ("pos", "move", "org"):
            tokens = _arguments(payload)
            valid_counts = (4, 6) if name == "move" else (2,)
            if tokens is None or len(tokens) not in valid_counts:
                continue
            values = _decimals(tokens[:4])
            if values is None:
                continue
            if len(tokens) == 6:
                if not all(_INT.fullmatch(token) for token in tokens[4:]):
                    continue
                times = int(tokens[4]), int(tokens[5])
                if times[1] < times[0]:
                    continue
                values += times
            parsed[name] = values
    return parsed


def _rectangle(coords: tuple[float, ...]) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = _coordinate_tuple(coords, 4, "裁剪坐标")
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


def build_clip_tag(
    x1: float, y1: float, x2: float, y2: float, *, inverse: bool = False,
    animate_to: tuple[float, float, float, float] | None = None,
    t1_ms: int | None = None, t2_ms: int | None = None,
) -> str:
    name = "iclip" if inverse else "clip"
    tags = [_tuple_tag(name, _rectangle((x1, y1, x2, y2)))]
    if animate_to is not None:
        animated = _tuple_tag(name, _rectangle(animate_to))
        if t1_ms is None and t2_ms is None:
            tags.append(f"\\t({animated})")
        elif t1_ms is not None and t2_ms is not None:
            first, last = _check_times(t1_ms, t2_ms)
            tags.append(f"\\t({first},{last},{animated})")
        else:
            raise ValueError("裁剪动画必须同时指定开始与结束时间。")
    return _block(tags)


def parse_clip_tag(tags: str) -> dict[str, Any] | None:
    for name, payload in _top_tags(tags):
        if name not in ("clip", "iclip"):
            continue
        tokens = _arguments(payload)
        if tokens is None or len(tokens) != 4:
            continue
        values = _decimals(tokens)
        if values is not None:
            x1, y1, x2, y2 = _rectangle(values)
            return dict(x1=x1, y1=y1, x2=x2, y2=y2, inverse=name == "iclip")
    return None

