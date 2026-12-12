"""ASS FX preset studio & SVG-to-\\p1 bridge helper (Track B).

Automatically delegates to Track A modules (`lyricsync.ass_fx_presets` and
`lyricsync.svg_to_ass`) once present, while providing a complete pure-Python
built-in fallback so Track B remains self-contained and immediately testable.
"""
from __future__ import annotations

from copy import deepcopy
import inspect
import math
import re
import uuid
import xml.etree.ElementTree as ET
from typing import Any

from lyricsync.ass_styles import rgba_to_ass_color
from lyricsync.editing import mapping_text
from lyricsync.export import strip_ass_override_tags
from lyricsync.graphemes import character_gaps
from lyricsync.model import Mapping, valid_time

GLOW_EFFECT_PREFIX = 'lyria-glow'
FX_CATEGORIES = ('glow', 'grad', 'fad', 'trans', 'clip', 'svg')


def _track_a_fx():
    try:
        from lyricsync import ass_fx_presets
        return ass_fx_presets
    except ImportError:
        return None


def _track_a_svg():
    try:
        from lyricsync import svg_to_ass
        return svg_to_ass
    except ImportError:
        return None


def _has_kwarg(fn, name: str) -> bool:
    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------------------
# Built-in curated FX preset catalog (v0.6.1)
# ---------------------------------------------------------------------------
_FALLBACK_FX_CATALOG: list[dict[str, Any]] = [
    # 1. Glow / Multi-outline (solid blurred underlayer + clean unbordered top)
    {
        'id': 'glow_moonlit_lilac',
        'category': 'glow',
        'name': '月色柔和光晕',
        'badge': '实心柔光',
        'description': '底层纯色实心 \\blur 散光 + 上层去黑边净字，通透不发虚。',
        'params': {'blur': 10.0, 'bord': 0.0, 'glow_color': '#B58CFF', 'glow_alpha': 0, 'top_color': '#FFFFFF', 'strip_top_outline': True, 'offset_x': 0.0, 'offset_y': 0.0},
    },
    {
        'id': 'glow_neon_drop',
        'category': 'glow',
        'name': '斜向偏移投影光',
        'badge': 'Δ(+3,+4)',
        'description': '底层向右下偏移 (3, 4) 像素并用 \\blur 柔化发光，上层清晰锐利。',
        'params': {'blur': 9.0, 'bord': 0.0, 'glow_color': '#67C6FF', 'glow_alpha': 0, 'top_color': '#FFFFFF', 'strip_top_outline': True, 'offset_x': 3.0, 'offset_y': 4.0},
    },
    {
        'id': 'glow_warm_gold',
        'category': 'glow',
        'name': '暖金舞台边缘光',
        'badge': '柔金晕',
        'description': '暖金实心柔光搭配轻微外扩，适合高潮/副歌金句。',
        'params': {'blur': 11.0, 'bord': 1.5, 'glow_color': '#FFC96B', 'glow_alpha': 0, 'top_color': '#FFFFFF', 'strip_top_outline': True, 'offset_x': 0.0, 'offset_y': 1.0},
    },
    # 2. Gradient (10 presets)
    {
        'id': 'grad_sakura_lilac',
        'category': 'grad',
        'name': '樱粉 → 月紫',
        'badge': '逐字渐变',
        'description': '从左到右逐字素平滑过渡樱花粉到月光紫。',
        'params': {'start_color': '#FF9EC4', 'end_color': '#B58CFF', 'grad_mode': 'char_1c'},
    },
    {
        'id': 'grad_sky_cloud',
        'category': 'grad',
        'name': '晴空冰蓝 → 云白',
        'badge': '逐字渐变',
        'description': '清透夏日晴空感蓝白横向渐变，适合日系抒情歌。',
        'params': {'start_color': '#58C4FF', 'end_color': '#FFFFFF', 'grad_mode': 'char_1c'},
    },
    {
        'id': 'grad_ocean_amethyst',
        'category': 'grad',
        'name': '深海琉璃 → 星夜紫',
        'badge': '逐字渐变',
        'description': '冷调海蓝至星夜紫过渡，层次细腻清晰。',
        'params': {'start_color': '#3FD2FF', 'end_color': '#8F6BFF', 'grad_mode': 'char_1c'},
    },
    {
        'id': 'grad_mint_breeze',
        'category': 'grad',
        'name': '薄荷青 → 晴风蓝',
        'badge': '逐字渐变',
        'description': '轻盈爽朗薄荷蓝调渐变，适合青春/电子曲风。',
        'params': {'start_color': '#6EF3C5', 'end_color': '#4CA8FF', 'grad_mode': 'char_1c'},
    },
    {
        'id': 'grad_sunrise_amber',
        'category': 'grad',
        'name': '晨曦金 → 珊瑚',
        'badge': '逐字渐变',
        'description': '温暖日出感横向文字染色渐变。',
        'params': {'start_color': '#FFE082', 'end_color': '#FF7E8A', 'grad_mode': 'char_1c'},
    },
    {
        'id': 'grad_champagne_gold',
        'category': 'grad',
        'name': '香槟白 → 鎏金琥珀',
        'badge': '逐字渐变',
        'description': '柔和高级感香槟鎏金渐变，适合片尾与副歌亮点。',
        'params': {'start_color': '#FFF7DC', 'end_color': '#FFB938', 'grad_mode': 'char_1c'},
    },
    {
        'id': 'grad_cyber_magenta',
        'category': 'grad',
        'name': '赛博青 → 电光玫红',
        'badge': '逐字渐变',
        'description': '高饱和霓虹双撞色渐变，冲击力强。',
        'params': {'start_color': '#00E5FF', 'end_color': '#FF3E9D', 'grad_mode': 'char_1c'},
    },
    {
        'id': 'grad_crimson_twilight',
        'category': 'grad',
        'name': '绯红赤焰 → 暗夜紫',
        'badge': '逐字渐变',
        'description': '燃系摇滚 / 战斗曲高张力红紫渐变。',
        'params': {'start_color': '#FF5263', 'end_color': '#7C4DFF', 'grad_mode': 'char_1c'},
    },
    {
        'id': 'grad_neon_outline',
        'category': 'grad',
        'name': '紫青霓虹描边',
        'badge': '逐字 \\3c',
        'description': '保持文字本色，仅让外描边从月紫过渡至冰青。',
        'params': {'start_color': '#B58CFF', 'end_color': '#56D4FF', 'grad_mode': 'char_3c'},
    },
    {
        'id': 'grad_time_flash',
        'category': 'grad',
        'name': '入场瞬变染色',
        'badge': '\\t 动画',
        'description': '从高光亮白随时间渐变过渡为主色调（无需拆字）。',
        'params': {'start_color': '#FFFFFF', 'end_color': '#C5A8FF', 'grad_mode': 'time', 't1_ms': 0, 't2_ms': 550},
    },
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
]

_FALLBACK_SVG_PRESETS: list[dict[str, Any]] = [
    {
        'id': 'gold_star',
        'name': '暖金五角星',
        'description': '适合贴在歌词句尾的双色暖金立体五角星图标。',
        'default_color': '#FFD452',
        'outline_color': '#E67E00',
        'svg': '<svg viewBox="0 0 100 100"><path d="M50 4 L63 35 L97 38 L71 60 L79 93 L50 75 L21 93 L29 60 L3 38 L37 35 Z"/></svg>',
    },
    {
        'id': 'heart',
        'name': '圆润爱心',
        'description': '三次贝塞尔曲线绘制的平滑心形角标，适合行内或独立点缀。',
        'default_color': '#FF8FB3',
        'outline_color': '#FFFFFF',
        'svg': '<svg viewBox="0 0 100 100"><path d="M50 86 C20 66 8 48 8 30 C8 16 19 8 32 8 C41 8 47 13 50 19 C53 13 59 8 68 8 C81 8 92 16 92 30 C92 48 80 66 50 86 Z"/></svg>',
    },
    {
        'id': 'star',
        'name': '四芒星光',
        'description': '精致菱形四芒星装饰图形，适合点缀副歌标题或句尾。',
        'default_color': '#FFE88A',
        'outline_color': '#E69A28',
        'svg': '<svg viewBox="0 0 100 100"><path d="M50 4 L62 38 L96 50 L62 62 L50 96 L38 62 L4 50 L38 38 Z"/></svg>',
    },
    {
        'id': 'ribbon_plate',
        'name': '斜切底板条',
        'description': '常用于歌名条、译者署名与注释框的平行四边形底板。',
        'default_color': '#7A54C7',
        'outline_color': '#FFFFFF',
        'svg': '<svg viewBox="0 0 320 60"><path d="M18 4 L316 4 L302 56 L4 56 Z"/></svg>',
    },
    {
        'id': 'sparkle',
        'name': '双星闪耀',
        'description': '大小组合星光粒子，叠加发光层氛围更佳。',
        'default_color': '#FFFFFF',
        'outline_color': '#B58CFF',
        'svg': '<svg viewBox="0 0 120 120"><path d="M44 10 L53 35 L78 44 L53 53 L44 78 L35 53 L10 44 L35 35 Z"/><path d="M90 64 L95 78 L109 83 L95 88 L90 102 L85 88 L71 83 L85 78 Z"/></svg>',
    },
    {
        'id': 'music_note',
        'name': '八分音符',
        'description': 'KTV 与歌名弹出常用音符标识。',
        'default_color': '#C2A3FF',
        'outline_color': '#FFFFFF',
        'svg': '<svg viewBox="0 0 100 100"><path d="M58 14 L84 22 L84 36 L68 31 L68 72 C68 83 57 90 45 88 C33 86 26 77 28 67 C30 57 41 51 54 54 C56 54 57 55 58 55 Z"/></svg>',
    },
    {
        'id': 'rounded_badge',
        'name': '圆角铭牌框',
        'description': '简洁圆角矩形卡片底框。',
        'default_color': '#2B223B',
        'outline_color': '#B58CFF',
        'svg': '<svg viewBox="0 0 280 72"><rect x="4" y="4" width="272" height="64" rx="18" ry="18"/></svg>',
    },
]


# ---------------------------------------------------------------------------
# Color & tag helpers
# ---------------------------------------------------------------------------
def _fmt_num(val: float) -> str:
    rounded = round(float(val), 2)
    if abs(rounded - round(rounded)) < 1e-6:
        return str(int(round(rounded)))
    return f'{rounded:.2f}'.rstrip('0').rstrip('.')


def _hex_to_ass_bgr(color: str) -> str:
    ass_argb = rgba_to_ass_color(color.strip(), 0)
    # rgba_to_ass_color -> &H00BBGGRR
    return f'&H{ass_argb[4:10]}&'


def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    c = color.strip()
    if not re.fullmatch(r'#[0-9A-Fa-f]{6}', c):
        raise ValueError(f'颜色格式无效：{color}（需要 #RRGGBB）')
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def _split_top_level_tags(prefix: str) -> list[str]:
    text = str(prefix or '').strip()
    if text.startswith('{') and text.endswith('}'):
        text = text[1:-1].strip()
    if not text:
        return []
    tokens: list[str] = []
    i = 0
    n = len(text)
    depth = 0
    cur: list[str] = []
    while i < n:
        ch = text[i]
        if ch == '\\' and depth == 0:
            if cur:
                tok = ''.join(cur).strip()
                if tok:
                    tokens.append(tok)
                cur = []
            cur.append(ch)
        else:
            if ch == '(':
                depth += 1
            elif ch == ')' and depth > 0:
                depth -= 1
            cur.append(ch)
        i += 1
    if cur:
        tok = ''.join(cur).strip()
        if tok:
            tokens.append(tok)
    return tokens


def _tag_key(token: str) -> str:
    m = re.match(r'^\\([0-9]?[a-zA-Z]+)', token)
    if not m:
        return ''
    name = m.group(1).lower()
    if name in ('c', '1c'):
        return '1c'
    return name


def merge_override_tags(existing_prefix: str, updates: dict[str, str | None]) -> str:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'merge_override_tags'):
        return mod.merge_override_tags(existing_prefix, updates)

    tokens = _split_top_level_tags(existing_prefix)
    norm_updates: dict[str, str | None] = {}
    for k, v in updates.items():
        lk = '1c' if k.lower() in ('c', '1c') else k.lower().lstrip('\\')
        norm_updates[lk] = None if v is None or str(v).strip() == '' else str(v).strip()

    kept: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        key = _tag_key(tok)
        if key and key in norm_updates:
            rep = norm_updates[key]
            if rep is not None and key not in seen:
                kept.append(rep if rep.startswith('\\') else '\\' + rep)
            seen.add(key)
        else:
            kept.append(tok if tok.startswith('\\') else '\\' + tok)

    for k, v in norm_updates.items():
        if k not in seen and v is not None:
            kept.append(v if v.startswith('\\') else '\\' + v)

    return '{' + ''.join(kept) + '}' if kept else ''


_ASS_DRAWING_SPAN_RE = re.compile(
    r'\{[^{}\r\n]*?\\p[1-9](?![0-9])[^{}\r\n]*\}.*?(?:\{[^{}\r\n]*?\\p0(?![0-9])[^{}\r\n]*\}|\Z)',
    re.DOTALL,
)


def clean_display_text(text: str, *, inline_placeholder: str = '') -> str:
    """Strip all ASS override blocks and \\p1...\\p0 drawing coordinates safely."""
    raw = str(text or '')
    if not raw:
        return ''
    try:
        from lyricsync import export as _exp
        if hasattr(_exp, 'strip_ass_tags_and_drawings'):
            return _exp.strip_ass_tags_and_drawings(raw, inline_placeholder=inline_placeholder)
    except Exception:
        pass
    without_drawings = _ASS_DRAWING_SPAN_RE.sub('', raw)
    remaining_plain = strip_ass_override_tags(without_drawings).replace('\\N', '\n').replace('\\n', '\n').replace('\\h', ' ').strip()
    if not remaining_plain:
        # Pure vector drawing cue has zero visible lyric text.
        return ''
    replaced = _ASS_DRAWING_SPAN_RE.sub(inline_placeholder, raw) if inline_placeholder else without_drawings
    cleaned = strip_ass_override_tags(replaced).replace('\\N', '\n').replace('\\n', '\n').replace('\\h', ' ')
    return cleaned.strip()


def is_vector_drawing_text(text: str) -> bool:
    raw = str(text or '')
    return bool(re.search(r'\{[^}\r\n]*\\p[1-9](?![0-9])', raw) and not clean_display_text(raw, inline_placeholder=''))


def get_fx_presets(category: str = 'all') -> list[dict[str, Any]]:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'get_fx_presets'):
        all_rows = mod.get_fx_presets('all')
        grad_count = sum(1 for r in all_rows if r.get('category') == 'grad')
        if grad_count >= 10:
            return mod.get_fx_presets(category)
    if category != 'all' and category not in FX_CATEGORIES:
        raise ValueError(f'未知特效分类：{category}')
    items = [p for p in _FALLBACK_FX_CATALOG if category == 'all' or p['category'] == category]
    return deepcopy(items)


def get_svg_presets() -> list[dict[str, Any]]:
    mod = _track_a_svg()
    if mod is not None and hasattr(mod, 'get_svg_presets'):
        rows = mod.get_svg_presets()
        if any(r.get('id') == 'gold_star' for r in rows):
            return rows
    return deepcopy(_FALLBACK_SVG_PRESETS)


def is_glow_effect(effect: str) -> bool:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'is_glow_effect'):
        return bool(mod.is_glow_effect(effect))
    return str(effect or '').startswith(GLOW_EFFECT_PREFIX)


def glow_parent_id(effect: str) -> str:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'glow_parent_id'):
        return str(mod.glow_parent_id(effect) or '')
    s = str(effect or '')
    prefix = GLOW_EFFECT_PREFIX + ':'
    return s[len(prefix):] if s.startswith(prefix) else ''


def build_glow_prefix_tags(
    *,
    blur: float = 10.0,
    bord: float = 0.0,
    glow_color: str = '#B58CFF',
    glow_alpha: int = 0,
    primary_alpha: int = 0,
    primary_color: str | None = None,
    extra_tags: str = '',
) -> str:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'build_glow_prefix_tags') and _has_kwarg(mod.build_glow_prefix_tags, 'primary_color'):
        return mod.build_glow_prefix_tags(
            blur=blur,
            bord=bord,
            glow_color=glow_color,
            glow_alpha=glow_alpha,
            primary_alpha=primary_alpha,
            primary_color=primary_color,
            extra_tags=extra_tags,
        )
    if not (0 <= float(blur) <= 100 and 0 <= float(bord) <= 100):
        raise ValueError('模糊度与描边厚度需在 0–100 之间。')
    if type(glow_alpha) is not int or not 0 <= glow_alpha <= 255:
        raise ValueError('发光透明度需在 0–255 之间。')
    if type(primary_alpha) is not int or not 0 <= primary_alpha <= 255:
        raise ValueError('主色透明度需在 0–255 之间。')
    glow_bgr = _hex_to_ass_bgr(glow_color)
    fill_bgr = _hex_to_ass_bgr(primary_color or glow_color)
    parts = [
        f'\\blur{_fmt_num(blur)}',
        f'\\bord{_fmt_num(bord)}',
        f'\\1c{fill_bgr}',
        f'\\3c{glow_bgr}',
        f'\\1a&H{primary_alpha:02X}&',
        f'\\3a&H{glow_alpha:02X}&',
        '\\shad0',
    ]
    if extra_tags:
        extra = extra_tags.strip()
        if extra.startswith('{') and extra.endswith('}'):
            extra = extra[1:-1].strip()
        if extra:
            parts.append(extra if extra.startswith('\\') else '\\' + extra)
    return '{' + ''.join(parts) + '}'


def _strip_color_tags_preserving_drawings(text: str, *, target: str | None = None) -> str:
    raw = str(text or '')
    if not raw:
        return ''
    targets = {'1c', 'c', '3c'} if target is None else ({'1c', 'c'} if target == '1c' else {'3c'})
    out: list[str] = []
    pos = 0
    in_drawing = False
    for m in re.finditer(r'\{([^{}\r\n]*)\}', raw):
        if m.start() > pos:
            out.append(raw[pos:m.start()])
        body = m.group(1)
        tokens = _split_top_level_tags(body)
        for tok in tokens:
            k = _tag_key(tok)
            if k == 'p':
                p_val = re.sub(r'^\\p', '', tok).strip()
                if p_val.isdigit():
                    in_drawing = int(p_val) > 0
        if in_drawing or any(_tag_key(tok) == 'p' for tok in tokens):
            out.append(m.group(0))
        else:
            kept = [tok for tok in tokens if _tag_key(tok) not in targets]
            if kept:
                out.append('{' + ''.join(kept) + '}')
        pos = m.end()
    if pos < len(raw):
        out.append(raw[pos:])
    return ''.join(out)


def strip_char_gradient_tags(text: str, *, target: str | None = None) -> str:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'strip_char_gradient_tags'):
        return mod.strip_char_gradient_tags(text, target=target)
    return _strip_color_tags_preserving_drawings(text, target=target)


def apply_glow_layers(
    project,
    *,
    target_ids: list[str] | None = None,
    scope: str = 'selected',
    blur: float = 10.0,
    bord: float = 0.0,
    glow_color: str = '#B58CFF',
    glow_alpha: int = 0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
    top_color: str | None = '#FFFFFF',
    strip_top_outline: bool = True,
    base_layer: int = 0,
    top_layer: int = 1,
    stack: bool = False,
) -> dict[str, Any]:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'apply_glow_layers') and _has_kwarg(mod.apply_glow_layers, 'top_color'):
        kwargs = dict(
            target_ids=target_ids,
            scope=scope,
            blur=blur,
            bord=bord,
            glow_color=glow_color,
            glow_alpha=glow_alpha,
            offset_x=offset_x,
            offset_y=offset_y,
            top_color=top_color,
            strip_top_outline=strip_top_outline,
            base_layer=base_layer,
            top_layer=top_layer,
        )
        if _has_kwarg(mod.apply_glow_layers, 'stack'):
            kwargs['stack'] = stack
        return mod.apply_glow_layers(project, **kwargs)

    if scope not in ('selected', 'cue_ids', 'all'):
        raise ValueError('无效的作用范围。')
    if not (-4000 <= float(offset_x) <= 4000 and -4000 <= float(offset_y) <= 4000):
        raise ValueError('偏移量超出 -4000..4000 像素范围。')
    if not (0 <= int(base_layer) <= 999 and 0 <= int(top_layer) <= 999):
        raise ValueError('图层编号须在 0–999 之间。')

    glow_tags = build_glow_prefix_tags(
        blur=blur,
        bord=bord,
        glow_color=glow_color,
        glow_alpha=glow_alpha,
        primary_alpha=glow_alpha,
        primary_color=glow_color,
    )
    effects_map = dict(project.settings.get('cue_ass_effects') or {})
    rows_by_id = {m.id: m for m in project.mappings}
    translations = {t.id: t.text for t in project.translations}

    def _is_glow_row(m: Mapping) -> bool:
        eff = (effects_map.get(m.id) or {}).get('effect', '')
        return m.id.startswith('glow-') or is_glow_effect(eff)

    if scope == 'all':
        parent_rows = [
            m for m in project.mappings
            if not _is_glow_row(m) and not m.ignored and (valid_time(m.start, m.end) or mapping_text(project, m, translations).strip())
        ]
    else:
        raw_ids = list(target_ids or [])
        resolved_ids: list[str] = []
        for cid in raw_ids:
            row = rows_by_id.get(cid)
            if row is None:
                raise ValueError(f'未找到字幕句：{cid}')
            if _is_glow_row(row):
                pid = glow_parent_id((effects_map.get(cid) or {}).get('effect', ''))
                if pid and pid in rows_by_id and not _is_glow_row(rows_by_id[pid]) and pid not in resolved_ids:
                    resolved_ids.append(pid)
            elif cid not in resolved_ids:
                resolved_ids.append(cid)
        parent_rows = [rows_by_id[cid] for cid in resolved_ids]

    if not parent_rows:
        raise ValueError('发光底层不可单独套发光，请先选择主字幕句。')

    locked = set(project.settings.get('manual_locked_ids', []))
    if any(p.id in locked for p in parent_rows):
        raise ValueError('目标中包含已锁定句，请先解锁后再应用发光字。')

    existing_glow_by_parent: dict[str, Mapping] = {}
    for m in project.mappings:
        pid = glow_parent_id((effects_map.get(m.id) or {}).get('effect', ''))
        if pid and pid != m.id:
            existing_glow_by_parent.setdefault(pid, m)

    created_ids: list[str] = []
    updated_ids: list[str] = []
    parent_ids: list[str] = []

    for parent in parent_rows:
        parent_ids.append(parent.id)
        p_fx = dict(effects_map.get(parent.id) or {})
        p_fx['layer'] = int(top_layer)
        raw_text = mapping_text(project, parent, translations)
        has_inline_1c = bool(re.search(r'\{[^}\r\n]*\\1?c&H', raw_text))
        top_updates: dict[str, str | None] = {}
        if strip_top_outline:
            top_updates['bord'] = '\\bord0'
            top_updates['shad'] = '\\shad0'
        if top_color and not has_inline_1c:
            top_updates['1c'] = f'\\1c{_hex_to_ass_bgr(top_color)}'
        if top_updates:
            merged_top = merge_override_tags(p_fx.get('prefix_tags', ''), top_updates)
            if merged_top:
                p_fx['prefix_tags'] = merged_top
        effects_map[parent.id] = p_fx

        glow_plain = clean_display_text(raw_text, inline_placeholder='').strip()
        if not glow_plain:
            glow_plain = _strip_color_tags_preserving_drawings(raw_text).strip() or raw_text

        glow_row = None if stack else existing_glow_by_parent.get(parent.id)
        if glow_row is not None:
            glow_row.start = parent.start
            glow_row.end = parent.end
            glow_row.style_id = parent.style_id
            glow_row.speaker_id = parent.speaker_id
            glow_row.speaker_name = parent.speaker_name
            glow_row.speaker_style = deepcopy(parent.speaker_style)
            glow_row.style_overrides = deepcopy(parent.style_overrides)
            glow_row.text_override = glow_plain
            glow_row.lyric_ids = []
            glow_row.translation_ids = []
            glow_row.text_role = parent.text_role
            glow_row.ignored = parent.ignored
            glow_row.confirmed = parent.confirmed
            glow_row.human_edited = True
            updated_ids.append(glow_row.id)
        else:
            new_id = 'glow-' + uuid.uuid4().hex[:12]
            glow_row = Mapping(
                id=new_id,
                translation_ids=[],
                lyric_ids=[],
                start=parent.start,
                end=parent.end,
                text_override=glow_plain,
                text_role=parent.text_role,
                confirmed=parent.confirmed,
                locked=False,
                ignored=parent.ignored,
                human_edited=True,
                speaker_id=parent.speaker_id,
                speaker_name=parent.speaker_name,
                speaker_style=deepcopy(parent.speaker_style),
                style_id=parent.style_id,
                style_overrides=deepcopy(parent.style_overrides),
                lineage_ids=[parent.id],
                reasons=['发光底层'],
            )
            idx = project.mappings.index(parent)
            project.mappings.insert(idx, glow_row)
            existing_glow_by_parent[parent.id] = glow_row
            created_ids.append(new_id)

        glow_fx_entry: dict[str, Any] = {
            'layer': int(base_layer),
            'prefix_tags': glow_tags,
            'effect': f'{GLOW_EFFECT_PREFIX}:{parent.id}',
            'offset_x': round(float(offset_x), 2),
            'offset_y': round(float(offset_y), 2),
        }
        # Inherit line-level anchors, fade, clip, and spatial transforms from parent prefix
        parent_prefix = str(p_fx.get('prefix_tags', '') or '').strip()
        if parent_prefix.startswith('{') and parent_prefix.endswith('}'):
            parent_prefix = parent_prefix[1:-1]
        mirror_updates: dict[str, str | None] = {}
        for tok in _split_top_level_tags(parent_prefix):
            key = _tag_key(tok)
            if key in ('pos', 'move', 'an', 'a', 'org', 'fad', 'fade', 'clip', 'iclip', 'frx', 'fry', 'frz', 'fax', 'fay', 'fscx', 'fscy'):
                mirror_updates[key] = tok
        if mirror_updates:
            glow_fx_entry['prefix_tags'] = merge_override_tags(glow_fx_entry['prefix_tags'], mirror_updates)
        effects_map[glow_row.id] = glow_fx_entry

    project.settings['cue_ass_effects'] = effects_map
    return {
        'created_glow_ids': created_ids,
        'updated_glow_ids': updated_ids,
        'parent_ids': parent_ids,
    }


def clear_glow_layers(
    project,
    *,
    target_ids: list[str] | None = None,
    scope: str = 'all',
) -> dict[str, Any]:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'clear_glow_layers'):
        return mod.clear_glow_layers(project, target_ids=target_ids, scope=scope)

    effects_map = dict(project.settings.get('cue_ass_effects') or {})
    target_set = set(target_ids or [])
    removed: list[str] = []
    parents_touched: set[str] = set()
    kept_mappings: list[Mapping] = []

    for m in project.mappings:
        fx = effects_map.get(m.id) or {}
        eff = fx.get('effect', '')
        pid = glow_parent_id(eff)
        if pid and (scope == 'all' or m.id in target_set or pid in target_set):
            removed.append(m.id)
            parents_touched.add(pid)
            effects_map.pop(m.id, None)
        else:
            kept_mappings.append(m)

    project.mappings = kept_mappings
    if removed:
        locked = set(project.settings.get('manual_locked_ids', []))
        locked -= set(removed)
        project.settings['manual_locked_ids'] = sorted(locked)
    for pid in parents_touched:
        p_fx = dict(effects_map.get(pid) or {})
        if p_fx.get('layer') == 1 and set(p_fx) == {'layer'}:
            effects_map.pop(pid, None)
        elif p_fx.get('layer') == 1:
            p_fx['layer'] = 0
            effects_map[pid] = p_fx
    project.settings['cue_ass_effects'] = effects_map
    return {'removed_ids': removed}


def build_char_gradient_text(text: str, start_color: str, end_color: str, *, target: str = '1c') -> str:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'strip_char_gradient_tags') and hasattr(mod, 'build_char_gradient_text'):
        return mod.build_char_gradient_text(text, start_color, end_color, target=target)
    if target not in ('1c', '3c'):
        raise ValueError('渐变目标标签仅支持 1c 或 3c。')
    r1, g1, b1 = _hex_to_rgb(start_color)
    r2, g2, b2 = _hex_to_rgb(end_color)
    cleaned_source = strip_char_gradient_tags(str(text or ''), target=target)

    tokens: list[tuple[bool, str]] = []
    drawing = False
    pos = 0
    block_or_esc = re.compile(r'\{[^{}\r\n]*\}|\\[Nnh]|\r\n|[\r\n]')
    for m in block_or_esc.finditer(cleaned_source):
        seg = cleaned_source[pos:m.start()]
        if seg:
            if drawing:
                tokens.append((False, seg))
            else:
                bounds = character_gaps(seg)
                for a, b in zip(bounds, bounds[1:]):
                    ch = seg[a:b]
                    tokens.append((not ch.isspace(), ch))
        tok = m.group(0)
        if tok.startswith('{'):
            for sub in _split_top_level_tags(tok[1:-1]):
                if _tag_key(sub) == 'p':
                    pv = re.sub(r'^\\p', '', sub).strip()
                    if pv.isdigit():
                        drawing = int(pv) > 0
            tokens.append((False, tok))
        elif tok in ('\r\n', '\r', '\n'):
            tokens.append((False, '\\N' if '\n' in tok else ''))
        else:
            tokens.append((False, tok))
        pos = m.end()
    tail = cleaned_source[pos:]
    if tail:
        if drawing:
            tokens.append((False, tail))
        else:
            bounds = character_gaps(tail)
            for a, b in zip(bounds, bounds[1:]):
                ch = tail[a:b]
                tokens.append((not ch.isspace(), ch))

    total = sum(1 for vis, _ in tokens if vis)
    if total == 0:
        return text
    out: list[str] = []
    vis_pos = 0
    for vis, ch in tokens:
        if not vis:
            out.append(ch)
            continue
        t = 0.0 if total == 1 else vis_pos / (total - 1)
        r = round(r1 + (r2 - r1) * t)
        g = round(g1 + (g2 - g1) * t)
        b = round(b1 + (b2 - b1) * t)
        out.append(f'{{\\{target}&H{b:02X}{g:02X}{r:02X}&}}{ch}')
        vis_pos += 1
    return ''.join(out)


def build_time_gradient_tag(start_color: str, end_color: str, *, t1_ms: int = 0, t2_ms: int = 600, target: str = '1c') -> str:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'build_time_gradient_tag'):
        return mod.build_time_gradient_tag(start_color, end_color, t1_ms=t1_ms, t2_ms=t2_ms, target=target)
    if target not in ('1c', '3c'):
        raise ValueError('渐变目标标签仅支持 1c 或 3c。')
    bgr1 = _hex_to_ass_bgr(start_color)
    bgr2 = _hex_to_ass_bgr(end_color)
    t1 = max(0, int(t1_ms))
    t2 = max(t1 + 1, int(t2_ms))
    return f'{{\\{target}{bgr1}\\t({t1},{t2},\\{target}{bgr2})}}'


def build_fad_tag(fade_in_ms: int = 200, fade_out_ms: int = 200) -> str:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'build_fad_tag'):
        return mod.build_fad_tag(fade_in_ms, fade_out_ms)
    a = max(0, int(fade_in_ms))
    b = max(0, int(fade_out_ms))
    return f'{{\\fad({a},{b})}}'


def parse_fad_tag(tags: str) -> tuple[int, int] | None:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'parse_fad_tag'):
        return mod.parse_fad_tag(tags)
    m = re.search(r'\\fad\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)', str(tags or ''))
    return (int(m.group(1)), int(m.group(2))) if m else None


def build_transform_tags(
    *,
    pos=None,
    move=None,
    org=None,
    frx=None,
    fry=None,
    frz=None,
    fax=None,
    fay=None,
    fscx=None,
    fscy=None,
    an=None,
) -> str:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'build_transform_tags'):
        return mod.build_transform_tags(
            pos=pos, move=move, org=org,
            frx=frx, fry=fry, frz=frz,
            fax=fax, fay=fay, fscx=fscx, fscy=fscy, an=an,
        )
    parts: list[str] = []
    if an is not None:
        parts.append(f'\\an{int(an)}')
    if pos is not None:
        parts.append(f'\\pos({_fmt_num(pos[0])},{_fmt_num(pos[1])})')
    if move is not None:
        parts.append('\\move(' + ','.join(_fmt_num(v) for v in move) + ')')
    if org is not None:
        parts.append(f'\\org({_fmt_num(org[0])},{_fmt_num(org[1])})')
    for key, val in (('frx', frx), ('fry', fry), ('frz', frz), ('fax', fax), ('fay', fay), ('fscx', fscx), ('fscy', fscy)):
        if val is not None:
            parts.append(f'\\{key}{_fmt_num(val)}')
    return '{' + ''.join(parts) + '}' if parts else ''


def parse_transform_tags(tags: str) -> dict[str, Any]:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'parse_transform_tags'):
        return mod.parse_transform_tags(tags)
    s = str(tags or '')
    out: dict[str, Any] = {}
    m = re.search(r'\\an(\d)', s)
    if m:
        out['an'] = int(m.group(1))
    m = re.search(r'\\pos\s*\(\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*\)', s)
    if m:
        out['pos'] = (float(m.group(1)), float(m.group(2)))
    m = re.search(r'\\move\s*\(\s*([-+]?\d+(?:\.\d+)?(?:\s*,\s*[-+]?\d+(?:\.\d+)?){3,5})\s*\)', s)
    if m:
        out['move'] = tuple(float(v.strip()) for v in m.group(1).split(','))
    m = re.search(r'\\org\s*\(\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*\)', s)
    if m:
        out['org'] = (float(m.group(1)), float(m.group(2)))
    for key in ('frx', 'fry', 'frz', 'fax', 'fay', 'fscx', 'fscy'):
        m = re.search(rf'\\{key}\s*([-+]?\d+(?:\.\d+)?)', s)
        if m:
            out[key] = float(m.group(1))
    return out


def build_clip_tag(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    inverse: bool = False,
    animate_to=None,
    t1_ms=None,
    t2_ms=None,
) -> str:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'build_clip_tag'):
        return mod.build_clip_tag(x1, y1, x2, y2, inverse=inverse, animate_to=animate_to, t1_ms=t1_ms, t2_ms=t2_ms)
    lx1, lx2 = sorted((float(x1), float(x2)))
    ly1, ly2 = sorted((float(y1), float(y2)))
    name = 'iclip' if inverse else 'clip'
    base = f'\\{name}({_fmt_num(lx1)},{_fmt_num(ly1)},{_fmt_num(lx2)},{_fmt_num(ly2)})'
    if animate_to is not None:
        ax1, ax2 = sorted((float(animate_to[0]), float(animate_to[2])))
        ay1, ay2 = sorted((float(animate_to[1]), float(animate_to[3])))
        t_head = f'{int(t1_ms)},{int(t2_ms)},' if (t1_ms is not None and t2_ms is not None) else ''
        base += f'\\t({t_head}\\{name}({_fmt_num(ax1)},{_fmt_num(ay1)},{_fmt_num(ax2)},{_fmt_num(ay2)}))'
    return '{' + base + '}'


def parse_clip_tag(tags: str) -> dict[str, Any] | None:
    mod = _track_a_fx()
    if mod is not None and hasattr(mod, 'parse_clip_tag'):
        return mod.parse_clip_tag(tags)
    m = re.search(
        r'\\(i?clip)\s*\(\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*,\s*([-+]?\d+(?:\.\d+)?)\s*\)',
        str(tags or ''),
    )
    if not m:
        return None
    x1, x2 = sorted((float(m.group(2)), float(m.group(4))))
    y1, y2 = sorted((float(m.group(3)), float(m.group(5))))
    return {'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2, 'inverse': m.group(1) == 'iclip'}


# ---------------------------------------------------------------------------
# SVG to ASS \p1 built-in fallback converter (used until Track A drops in)
# ---------------------------------------------------------------------------
_PATH_TOKEN_RE = re.compile(r'[A-Za-z]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?')


def _tokenize_path(d: str) -> list[str]:
    return _PATH_TOKEN_RE.findall(str(d or ''))


def _parse_svg_path_cmds(d: str) -> tuple[list[tuple[str, list[float]]], tuple[float, float, float, float]]:
    tokens = _tokenize_path(d)
    if not tokens:
        raise ValueError('SVG 路径数据为空。')
    cmds: list[tuple[str, list[float]]] = []
    idx = 0
    n = len(tokens)
    cur_x = cur_y = 0.0
    sub_x = sub_y = 0.0
    last_c2: tuple[float, float] | None = None
    last_q2: tuple[float, float] | None = None
    last_cmd = ''
    pts_x: list[float] = []
    pts_y: list[float] = []

    def add_pt(x: float, y: float):
        pts_x.append(x)
        pts_y.append(y)

    def read_num() -> float:
        nonlocal idx
        if idx >= n or tokens[idx].isalpha():
            raise ValueError(f'SVG 路径坐标缺失（索引 {idx}）。')
        val = float(tokens[idx])
        idx += 1
        return val

    def has_num() -> bool:
        return idx < n and not tokens[idx].isalpha()

    cmd = ''
    while idx < n:
        if tokens[idx].isalpha():
            cmd = tokens[idx]
            idx += 1
        elif not cmd:
            raise ValueError('SVG 路径必须以指令字母（如 M）开头。')

        ucmd = cmd.upper()
        rel = cmd.islower()
        if ucmd == 'Z':
            cmds.append(('l', [sub_x, sub_y]))
            cur_x, cur_y = sub_x, sub_y
            last_c2 = last_q2 = None
            last_cmd = ucmd
            continue

        if ucmd == 'M':
            first_pair = True
            while has_num():
                x, y = read_num(), read_num()
                if rel:
                    x += cur_x
                    y += cur_y
                if first_pair:
                    cmds.append(('m', [x, y]))
                    sub_x, sub_y = x, y
                    first_pair = False
                    cmd = 'l' if rel else 'L'
                else:
                    cmds.append(('l', [x, y]))
                cur_x, cur_y = x, y
                add_pt(x, y)
            last_c2 = last_q2 = None
            last_cmd = 'M'
        elif ucmd == 'L':
            while has_num():
                x, y = read_num(), read_num()
                if rel:
                    x += cur_x
                    y += cur_y
                cmds.append(('l', [x, y]))
                cur_x, cur_y = x, y
                add_pt(x, y)
            last_c2 = last_q2 = None
            last_cmd = 'L'
        elif ucmd == 'H':
            while has_num():
                x = read_num() + (cur_x if rel else 0.0)
                cmds.append(('l', [x, cur_y]))
                cur_x = x
                add_pt(cur_x, cur_y)
            last_c2 = last_q2 = None
            last_cmd = 'H'
        elif ucmd == 'V':
            while has_num():
                y = read_num() + (cur_y if rel else 0.0)
                cmds.append(('l', [cur_x, y]))
                cur_y = y
                add_pt(cur_x, cur_y)
            last_c2 = last_q2 = None
            last_cmd = 'V'
        elif ucmd == 'C':
            while has_num():
                x1, y1, x2, y2, x, y = (read_num() for _ in range(6))
                if rel:
                    x1 += cur_x; y1 += cur_y
                    x2 += cur_x; y2 += cur_y
                    x += cur_x; y += cur_y
                cmds.append(('b', [x1, y1, x2, y2, x, y]))
                add_pt(x1, y1); add_pt(x2, y2); add_pt(x, y)
                last_c2 = (x2, y2)
                last_q2 = None
                cur_x, cur_y = x, y
            last_cmd = 'C'
        elif ucmd == 'S':
            while has_num():
                x2, y2, x, y = (read_num() for _ in range(4))
                if rel:
                    x2 += cur_x; y2 += cur_y
                    x += cur_x; y += cur_y
                if last_cmd in ('C', 'S') and last_c2 is not None:
                    x1 = 2 * cur_x - last_c2[0]
                    y1 = 2 * cur_y - last_c2[1]
                else:
                    x1, y1 = cur_x, cur_y
                cmds.append(('b', [x1, y1, x2, y2, x, y]))
                add_pt(x1, y1); add_pt(x2, y2); add_pt(x, y)
                last_c2 = (x2, y2)
                last_q2 = None
                cur_x, cur_y = x, y
                last_cmd = 'S'
        elif ucmd in ('Q', 'T'):
            while has_num():
                if ucmd == 'Q':
                    qx, qy, x, y = (read_num() for _ in range(4))
                    if rel:
                        qx += cur_x; qy += cur_y; x += cur_x; y += cur_y
                else:
                    x, y = read_num(), read_num()
                    if rel:
                        x += cur_x; y += cur_y
                    if last_cmd in ('Q', 'T') and last_q2 is not None:
                        qx = 2 * cur_x - last_q2[0]
                        qy = 2 * cur_y - last_q2[1]
                    else:
                        qx, qy = cur_x, cur_y
                c1x = cur_x + 2.0 / 3.0 * (qx - cur_x)
                c1y = cur_y + 2.0 / 3.0 * (qy - cur_y)
                c2x = x + 2.0 / 3.0 * (qx - x)
                c2y = y + 2.0 / 3.0 * (qy - y)
                cmds.append(('b', [c1x, c1y, c2x, c2y, x, y]))
                add_pt(c1x, c1y); add_pt(c2x, c2y); add_pt(x, y)
                last_q2 = (qx, qy)
                last_c2 = None
                cur_x, cur_y = x, y
                last_cmd = ucmd
        elif ucmd == 'A':
            # Simplified chord/bezier arc fallback when Track A isn't loaded yet
            while has_num():
                _rx, _ry, _rot, _large, _sweep, x, y = (read_num() for _ in range(7))
                if rel:
                    x += cur_x; y += cur_y
                cmds.append(('l', [x, y]))
                add_pt(x, y)
                cur_x, cur_y = x, y
                last_c2 = last_q2 = None
            last_cmd = 'A'
        else:
            raise ValueError(f'暂不支持的 SVG 路径指令：{cmd}')

    if not cmds or not pts_x:
        raise ValueError('未解析到有效的 SVG 绘图命令。')
    return cmds, (min(pts_x), min(pts_y), max(pts_x), max(pts_y))


def _shape_to_path(elem: ET.Element) -> str | None:
    tag = elem.tag.split('}')[-1].lower()
    if tag == 'path':
        return elem.attrib.get('d', '')
    if tag == 'rect':
        x = float(elem.attrib.get('x', 0))
        y = float(elem.attrib.get('y', 0))
        w = float(elem.attrib.get('width', 0))
        h = float(elem.attrib.get('height', 0))
        rx = min(float(elem.attrib.get('rx', elem.attrib.get('ry', 0)) or 0), w / 2)
        ry = min(float(elem.attrib.get('ry', elem.attrib.get('rx', 0)) or 0), h / 2)
        if rx <= 0 or ry <= 0:
            return f'M{x} {y} L{x + w} {y} L{x + w} {y + h} L{x} {y + h} Z'
        k = 0.5522847498
        cx, cy = rx * k, ry * k
        return (
            f'M{x + rx} {y} L{x + w - rx} {y} '
            f'C{x + w - rx + cx} {y} {x + w} {y + ry - cy} {x + w} {y + ry} '
            f'L{x + w} {y + h - ry} '
            f'C{x + w} {y + h - ry + cy} {x + w - rx + cx} {y + h} {x + w - rx} {y + h} '
            f'L{x + rx} {y + h} '
            f'C{x + rx - cx} {y + h} {x} {y + h - ry + cy} {x} {y + h - ry} '
            f'L{x} {y + ry} '
            f'C{x} {y + ry - cy} {x + rx - cx} {y} {x + rx} {y} Z'
        )
    if tag in ('circle', 'ellipse'):
        cx = float(elem.attrib.get('cx', 0))
        cy = float(elem.attrib.get('cy', 0))
        rx = float(elem.attrib.get('r' if tag == 'circle' else 'rx', 0))
        ry = float(elem.attrib.get('r' if tag == 'circle' else 'ry', 0))
        k = 0.5522847498
        ox, oy = rx * k, ry * k
        return (
            f'M{cx} {cy - ry} '
            f'C{cx + ox} {cy - ry} {cx + rx} {cy - oy} {cx + rx} {cy} '
            f'C{cx + rx} {cy + oy} {cx + ox} {cy + ry} {cx} {cy + ry} '
            f'C{cx - ox} {cy + ry} {cx - rx} {cy + oy} {cx - rx} {cy} '
            f'C{cx - rx} {cy - oy} {cx - ox} {cy - ry} {cx} {cy - ry} Z'
        )
    if tag in ('polygon', 'polyline'):
        nums = [float(v) for v in re.findall(r'[-+]?(?:\d*\.\d+|\d+\.?)', elem.attrib.get('points', ''))]
        if len(nums) >= 4:
            pairs = [f'{nums[i]} {nums[i + 1]}' for i in range(0, len(nums) - 1, 2)]
            body = 'M' + ' L'.join(pairs) + (' Z' if tag == 'polygon' else '')
            return body
    return None


def svg_path_to_ass_drawing(
    d: str,
    *,
    scale: float = 1.0,
    translate_x: float = 0.0,
    translate_y: float = 0.0,
    precision: int = 1,
) -> str:
    mod = _track_a_svg()
    if mod is not None and hasattr(mod, 'svg_path_to_ass_drawing'):
        return mod.svg_path_to_ass_drawing(
            d,
            scale=scale,
            translate_x=translate_x,
            translate_y=translate_y,
            precision=precision,
        )
    cmds, _ = _parse_svg_path_cmds(d)

    def fmt(val: float) -> str:
        r = round(val, precision)
        if precision == 0 or abs(r - round(r)) < 1e-6:
            return str(int(round(r)))
        return f'{r:.{precision}f}'.rstrip('0').rstrip('.')

    parts: list[str] = []
    for kind, coords in cmds:
        scaled = []
        for idx in range(0, len(coords), 2):
            scaled.append(fmt(coords[idx] * scale + translate_x))
            scaled.append(fmt(coords[idx + 1] * scale + translate_y))
        parts.append(kind + ' ' + ' '.join(scaled))
    return ' '.join(parts)


def svg_to_ass_override(
    svg_text: str,
    *,
    target_x: float = 960.0,
    target_y: float = 540.0,
    max_width: float = 320.0,
    max_height: float = 320.0,
    primary_color: str | None = None,
    outline_color: str | None = None,
    bord: float = 0.0,
    blur: float = 0.0,
    an: int = 7,
) -> dict[str, Any]:
    mod = _track_a_svg()
    if mod is not None and hasattr(mod, 'svg_to_ass_override'):
        return mod.svg_to_ass_override(
            svg_text,
            target_x=target_x,
            target_y=target_y,
            max_width=max_width,
            max_height=max_height,
            primary_color=primary_color,
            outline_color=outline_color,
            bord=bord,
            blur=blur,
            an=an,
        )

    raw = str(svg_text or '').strip()
    if not raw:
        raise ValueError('请提供 SVG 代码或路径指令。')

    paths: list[str] = []
    if raw.lstrip().startswith('<'):
        try:
            root = ET.fromstring(raw)
        except ET.ParseError as exc:
            raise ValueError(f'SVG XML 解析失败：{exc}') from exc
        for elem in root.iter():
            p = _shape_to_path(elem)
            if p:
                paths.append(p)
        if not paths:
            raise ValueError('SVG 中未找到 <path>/<rect>/<circle>/<ellipse>/<polygon> 等有效图形。')
    else:
        paths = [raw]

    parsed = [_parse_svg_path_cmds(p) for p in paths]
    min_x = min(b[0] for _, b in parsed)
    min_y = min(b[1] for _, b in parsed)
    max_x = max(b[2] for _, b in parsed)
    max_y = max(b[3] for _, b in parsed)
    src_w = max(1e-3, max_x - min_x)
    src_h = max(1e-3, max_y - min_y)
    scale = min(float(max_width) / src_w, float(max_height) / src_h)
    scaled_w = src_w * scale
    scaled_h = src_h * scale

    draw_parts: list[str] = []
    for p in paths:
        draw_parts.append(
            svg_path_to_ass_drawing(
                p,
                scale=scale,
                translate_x=-min_x * scale,
                translate_y=-min_y * scale,
                precision=1,
            )
        )
    drawing = ' '.join(draw_parts)

    px = round(float(target_x) - scaled_w / 2.0) if int(an) == 7 else round(float(target_x))
    py = round(float(target_y) - scaled_h / 2.0) if int(an) == 7 else round(float(target_y))
    tags = [f'\\an{int(an)}', f'\\pos({px},{py})']
    if primary_color:
        tags.append(f'\\1c{_hex_to_ass_bgr(primary_color)}')
    if outline_color:
        tags.append(f'\\3c{_hex_to_ass_bgr(outline_color)}')
    tags.append(f'\\bord{_fmt_num(bord)}')
    if blur > 0:
        tags.append(f'\\blur{_fmt_num(blur)}')
    prefix_no_p1 = '{' + ''.join(tags) + '}'
    ass_text = '{' + ''.join(tags) + '\\p1}' + drawing + '{\\p0}'
    return {
        'ass_text': ass_text,
        'drawing': drawing,
        'prefix_tags': prefix_no_p1,
        'bounds': [round(min_x, 2), round(min_y, 2), round(max_x, 2), round(max_y, 2)],
        'scaled_size': [round(scaled_w, 1), round(scaled_h, 1)],
        'shape_count': len(paths),
    }


def svg_to_inline_ass(
    svg_text: str,
    *,
    font_size: int = 48,
    scale_em: float = 0.92,
    primary_color: str | None = None,
    outline_color: str | None = None,
    bord: float = 1.5,
    blur: float = 0.0,
    baseline_offset: int | None = None,
) -> dict[str, Any]:
    mod = _track_a_svg()
    if mod is not None and hasattr(mod, 'svg_to_inline_ass'):
        return mod.svg_to_inline_ass(
            svg_text,
            font_size=font_size,
            scale_em=scale_em,
            primary_color=primary_color,
            outline_color=outline_color,
            bord=bord,
            blur=blur,
            baseline_offset=baseline_offset,
        )

    raw = str(svg_text or '').strip()
    if not raw:
        raise ValueError('请提供 SVG 代码或路径指令。')

    paths: list[str] = []
    if raw.lstrip().startswith('<'):
        try:
            root = ET.fromstring(raw)
        except ET.ParseError as exc:
            raise ValueError(f'SVG XML 解析失败：{exc}') from exc
        for elem in root.iter():
            p = _shape_to_path(elem)
            if p:
                paths.append(p)
        if not paths:
            raise ValueError('SVG 中未找到有效矢量图形。')
    else:
        paths = [raw]

    parsed = [_parse_svg_path_cmds(p) for p in paths]
    min_x = min(b[0] for _, b in parsed)
    min_y = min(b[1] for _, b in parsed)
    max_x = max(b[2] for _, b in parsed)
    max_y = max(b[3] for _, b in parsed)
    src_w = max(1e-3, max_x - min_x)
    src_h = max(1e-3, max_y - min_y)
    target_px = max(8.0, float(font_size) * float(scale_em))
    scale = target_px / src_h
    scaled_w = src_w * scale
    scaled_h = src_h * scale

    draw_parts = [
        svg_path_to_ass_drawing(
            p,
            scale=scale,
            translate_x=-min_x * scale,
            translate_y=-min_y * scale,
            precision=1,
        )
        for p in paths
    ]
    drawing = ' '.join(draw_parts)
    pbo = int(baseline_offset) if baseline_offset is not None else round(-scaled_h * 0.14)
    tags = ['\\p1', f'\\pbo{pbo}']
    if primary_color:
        tags.append(f'\\1c{_hex_to_ass_bgr(primary_color)}')
    if outline_color:
        tags.append(f'\\3c{_hex_to_ass_bgr(outline_color)}')
    tags.append(f'\\bord{_fmt_num(max(0.0, float(bord)))}')
    if float(blur) > 0:
        tags.append(f'\\blur{_fmt_num(float(blur))}')
    tags.append('\\shad0')
    ass_inline = '{' + ''.join(tags) + '}' + drawing + '{\\p0\\r}'
    return {
        'ass_inline': ass_inline,
        'drawing': drawing,
        'scaled_size': [round(scaled_w, 1), round(scaled_h, 1)],
        'shape_count': len(paths),
    }


def _ass_bgr_to_hex(bgr_token: str) -> str | None:
    m = re.fullmatch(r'&H([0-9A-Fa-f]{6})&?', bgr_token.strip())
    if not m:
        return None
    val = m.group(1).upper()
    return f'#{val[4:6]}{val[2:4]}{val[0:2]}'


def extract_char_gradient_pair(text: str) -> dict[str, str] | None:
    """Detect per-character \\1c or \\3c gradient endpoints outside \\p1 drawings."""
    raw = _ASS_DRAWING_SPAN_RE.sub('', str(text or ''))
    hits_1c = [_ass_bgr_to_hex(m.group(1)) for m in re.finditer(r'\\1?c(&H[0-9A-Fa-f]{6}&?)', raw)]
    hits_1c = [h for h in hits_1c if h]
    if len(hits_1c) >= 2:
        return {'target': '1c', 'start_color': hits_1c[0], 'end_color': hits_1c[-1]}
    hits_3c = [_ass_bgr_to_hex(m.group(1)) for m in re.finditer(r'\\3c(&H[0-9A-Fa-f]{6}&?)', raw)]
    hits_3c = [h for h in hits_3c if h]
    if len(hits_3c) >= 2:
        return {'target': '3c', 'start_color': hits_3c[0], 'end_color': hits_3c[-1]}
    return None


def preserve_fx_on_clean_edit(old_raw: str, new_clean: str, *, cached_gradient: dict[str, str] | None = None) -> str:
    """Reapply leading override tags, inline SVG icons, and char gradients when user edits plain text."""
    raw = str(old_raw or '')
    edited = str(new_clean or '')
    if '{' in edited:
        return edited

    # Extract inline SVG fragments from old_raw and map placeholders like [图形] back
    inline_svgs = _ASS_DRAWING_SPAN_RE.findall(raw)
    leading = ''
    body_start = 0
    if raw.startswith('{') and not _ASS_DRAWING_SPAN_RE.match(raw):
        end_brace = raw.find('}')
        if end_brace > 0 and '\\' in raw[:end_brace]:
            blk = strip_char_gradient_tags(raw[:end_brace + 1])
            if blk:
                leading = blk
                body_start = end_brace + 1

    grad = cached_gradient or extract_char_gradient_pair(raw[body_start:])

    result_text = edited
    if inline_svgs and '[图形]' in result_text:
        for frag in inline_svgs:
            result_text = result_text.replace('[图形]', frag, 1)
    elif inline_svgs and '[图标]' in result_text:
        for frag in inline_svgs:
            result_text = result_text.replace('[图标]', frag, 1)

    if grad and grad.get('start_color') and grad.get('end_color'):
        target = grad.get('target', '1c')
        if target in ('1c', '3c'):
            result_text = build_char_gradient_text(
                result_text,
                grad['start_color'],
                grad['end_color'],
                target=target,
            )

    if leading and not result_text.startswith(leading):
        result_text = leading + result_text
    return result_text


def parse_svg_file(path: str) -> str:
    from pathlib import Path
    p = Path(path)
    if not p.is_file():
        raise ValueError('找不到所选的 SVG 文件。')
    if p.stat().st_size > 2 * 1024 * 1024:
        raise ValueError('SVG 文件超过 2 MB，请先精简后再导入。')
    return p.read_text(encoding='utf-8-sig')
