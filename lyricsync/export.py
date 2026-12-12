"""Validated main-lyric event construction; source ASS is never copied."""
from __future__ import annotations

from pathlib import Path
import math
from decimal import Decimal, ROUND_HALF_UP
from bisect import bisect_left
import unicodedata
import os
import shutil
import tempfile
import json
import re

from .model import valid_time, TIME_EPSILON
from .storage import atomic_text, protect_output
from .project_document import document_inputs as protected_project_inputs
from .subtitles import ass_time, _top_tags
from .editing import mapping_text, segments


def _exceeds_video_duration(end, duration):
    """Use one tolerance for export validation and explicit time omissions."""
    return bool(duration and end > duration + TIME_EPSILON)


def ready_for_final_export(project, row):
    """Manual review or verified vocal timing for this exact occurrence and interval."""
    if row.confirmed:
        return True
    if row.method != 'candidate_vocal' or not valid_time(row.start, row.end):
        return False
    records = project.settings.get('verified_vocal_timing', {})
    mark = records.get(row.id) if isinstance(records, dict) else None
    return (isinstance(mark, list) and len(mark) == 3 and
            mark[:2] == [row.start, row.end] and isinstance(mark[2], str) and
            mark[2].startswith('candidate:') and mark[2] in row.reasons)


def current_deletions(records, active_ids):
    """Retain only live import coverage; never convert retired slices to whole lines.

    Leave malformed active records to normal validation rather than accepting a
    damaged record as evidence that every character was accounted for.
    """
    kept = []
    for record in records:
        ids = record.get('translation_ids') if isinstance(record, dict) else None
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            kept.append(record)
            continue
        retired = {i for i in ids if i not in active_ids}
        if not retired:
            kept.append(record)
            continue
        live = [i for i in ids if i not in retired]
        if not live:
            continue
        retained = dict(record, translation_ids=live)
        parts = retained.get('text_segments')
        if isinstance(parts, list) and parts:
            retained['text_segments'] = [s for s in parts if not isinstance(s, dict)
                                         or not isinstance(s.get('id'), str) or s['id'] not in retired]
            if not retained['text_segments']:
                continue
        kept.append(retained)
    return kept


def validate_project(project, draft=False):
    problems = []
    try:project.validate_timeline()
    except ValueError as exc:problems.append(str(exc))
    # Check each identity namespace before lookup dictionaries can hide records.
    for label, rows in (("译文", project.translations), ("原文", project.lyrics),
                        ('识别片段', project.visuals), ('字幕条目', project.mappings)):
        if len({row.id for row in rows}) != len(rows):
            problems.append(label + "存在重复 ID")
    translations = {u.id: u for u in project.translations}
    lyrics = {u.id for u in project.lyrics}
    visuals = {u.id for u in project.visuals}
    # Provenance is measured against original imports, not transient capsule
    # records. Validate each reference before projecting it onto an original.
    origins = {i: t for i, t in translations.items() if not t.subtitle_metadata.get('capsule_derived')}
    translation_text = {i: t.text for i, t in translations.items()}
    ranges_by_id = {}
    def record_ranges(mapping):
        for part in segments(project, mapping, translation_text):
            i, a, b = part.get('id'), part.get('start'), part.get('end')
            if (not isinstance(i, str) or i not in translations or type(a) is not int or
                    type(b) is not int or not 0 <= a <= b <= len(translations[i].text)):
                raise ValueError('拆分片段关联异常，请重新检查该句')
            ranges_by_id.setdefault(i, []).append((a, b))
    if project.warnings and not draft:
        # Parser warnings must be explicitly acknowledged in project review.
        if not project.settings.get("parser_acknowledged", False):
            problems.append('请先查看并确认工程提示：' + "; ".join(project.warnings))
    effects_map = project.settings.get("cue_ass_effects", {})
    if not isinstance(effects_map, dict):
        effects_map = {}
    for mapping in project.mappings:
        if mapping.ignored:
            problems.append(mapping.id + '：该句译文处于忽略状态，正式导出前请恢复或处理')
            continue
        cue_fx = effects_map.get(mapping.id) if isinstance(effects_map.get(mapping.id), dict) else {}
        fx_effect = str(cue_fx.get("effect", "") or "")
        is_manual_fx_layer = (
            not mapping.translation_ids
            and mapping.text_override is not None
            and (
                mapping.id.startswith(("glow-", "svg-", "layer-"))
                or fx_effect.startswith(("lyria-glow", "lyria-layer", "lyria-svg"))
            )
        )
        if (mapping.text_role == 'translation' and not mapping.translation_ids and not is_manual_fx_layer
                or not set(mapping.translation_ids) <= translations.keys()):
            problems.append(mapping.id + "：译文 ID 无效")
        if len(set(mapping.translation_ids)) != len(mapping.translation_ids):
            problems.append(mapping.id + "：重复译文 ID")
        if not mapping_text(project,mapping,translation_text).strip():problems.append(mapping.id+'：字幕内容为空')
        try:
            record_ranges(mapping)
        except (TypeError, ValueError, AttributeError, KeyError):
            problems.append(mapping.id+'：拆分片段关联异常，请重新检查该句')
        if not set(mapping.lyric_ids) <= lyrics or not set(mapping.visual_ids) <= visuals:
            problems.append(mapping.id + '：关联的原文或识别记录无效')
        if not valid_time(mapping.start, mapping.end):
            problems.append(mapping.id + "：缺少合法视觉时间")
        elif _exceeds_video_duration(mapping.end, project.video.get("duration")):
            problems.append(mapping.id + "：时间超出视频")
        if not draft and not ready_for_final_export(project, mapping):
            problems.append(mapping.id + "：字幕尚未确认（可选择导出草稿）")
        if not draft and not mapping.visual_ids and not ready_for_final_export(project, mapping):
            problems.append(mapping.id + '：尚未人工确认且无识别时间参考')
    # Explicitly deleted cues are retained as provenance, not exported. Their
    # source ranges count as intentionally removed rather than accidental loss.
    from .model import Mapping
    for deleted in current_deletions(project.settings.get('deleted_mappings', []), translations):
        try:
            removed = Mapping(**deleted)
            if not isinstance(removed.translation_ids, list) or not all(isinstance(i, str) for i in removed.translation_ids):
                raise ValueError('已删除字幕的译文 ID 无效')
            record_ranges(removed)
        except (TypeError, ValueError, AttributeError, KeyError):
            problems.append('已删除字幕的原始记录无效')

    def complete(ranges, length):
        end = 0
        for a, b in sorted(ranges):
            if a > end:
                break
            end = max(end, b)
        return end >= length

    from .translation_pairing_draft import legacy_origin_spans
    spans = {}
    legacy = {}
    for identity, ranges in ranges_by_id.items():
        item = translations[identity]
        try:
            resolved = legacy_origin_spans(identity, translations)
        except (KeyError, ValueError, TypeError, RecursionError):
            problems.append('译文切片来源无效：' + identity)
            continue
        if item.subtitle_metadata.get('capsule_derived') and 'origin_ids' in item.subtitle_metadata and 'origin_translation_id' not in item.subtitle_metadata:
            legacy[identity] = resolved
        else:
            origin, begin, _ = resolved[0]
            spans.setdefault(origin, []).extend((begin+a, begin+b) for a, b in ranges)
    if legacy:
        from .capsule_pairing import state as capsule_state
        try:
            # Old capsules store origin IDs, not slice offsets. Promote a root
            # only when *every* piece is bound and its complete text is accounted
            # for by a live cue or explicit tombstone; do not match by spelling.
            st = capsule_state(project)
            bound = {i for g in st['groups'] for i in g['piece_ids']}
            incomplete = {o for piece in st['pieces']
                          if (piece['id'] not in bound or not complete(
                              ranges_by_id.get('capsule-' + piece['id'], ()), len(piece['text'])))
                          for o in piece['origins']}
            for identity, resolved in legacy.items():
                if complete(ranges_by_id[identity], len(translations[identity].text)):
                    for origin, a, b in resolved:
                        if origin not in incomplete:
                            spans.setdefault(origin, []).append((a, b))
        except (KeyError, ValueError, TypeError, AttributeError):
            problems.append('译文配对记录格式无效，请重新检查配对草案')
    missing = origins.keys() - spans.keys()
    if missing:
        problems.append(f'仍有 {len(missing)} 句导入译文未排入时间轴')
    for i, ranges in spans.items():
        if not complete(ranges, len(origins[i].text)):
            problems.append('译文拆分后仍有未分配的文字：'+origins[i].text)
    if not project.mappings:
        problems.append('当前没有可导出的字幕')
    return list(dict.fromkeys(problems))


def escape_text(text):
    # ASS has no escaped-backslash syntax: doubling one still lets the second
    # slash consume N/n/h. An invisible WORD JOINER separates each literal slash
    # from the next character (also used by FFmpeg's plain-text ASS encoder).
    # Keep an explicit header marker so our importer can remove exactly the
    # inserted joiner without stripping a user's original Unicode characters.
    # The empty block after an escaped opening brace prevents VSFilter from
    # swallowing the remaining text; literal braces still need libass to render
    # exactly. Never turn user-provided override-looking text into live tags.
    text=text.replace("\r\n", "\n").replace("\r", "\n")
    return ''.join('\\\u2060' if char=='\\' else r'\{{}' if char=='{' else
                   r'\N' if char=='\n' else char for char in text)


_ASS_OVERRIDE_BLOCK_RE = re.compile(r'\{\\[^}\r\n]*\}')


# Consume ASS escapes before looking for braces: an escaped opening brace
# is visible lyric text, not the start of a drawing/position override.
_ASS_TOKENS = re.compile(r"\\[Nnh{}\\]|\{\\[^{}\r\n]*\}|\r\n|[\r\n]")
_ASS_ESCAPES = {r"\N": "\n", r"\n": "\n", r"\h": " ", r"\{": "{",
                r"\}": "}", "\\\\": "\\", "\r\n": "\n", "\r": "\n", "\n": "\n"}


def _ass_fragments(text):
    """Yield contiguous (kind, raw) runs; a drawing, including its tags, is atomic."""
    cursor = 0
    drawing_start = None
    for match in _ASS_TOKENS.finditer(text):
        token = match[0]
        if drawing_start is None and match.start() > cursor:
            yield "text", text[cursor:match.start()]
        if token.startswith("{"):
            mode = None
            for tag in _top_tags(token[1:-1]):
                switch = re.fullmatch(r"p\s*([0-9])", tag.strip(), re.IGNORECASE)
                if switch:
                    mode = switch[1] != "0"
            if drawing_start is None:
                if mode:
                    drawing_start = match.start()
                else:
                    yield "tag", token
            elif mode is False:
                yield "drawing", text[drawing_start:match.end()]
                drawing_start = None
        elif drawing_start is None:
            yield "escape", token
        cursor = match.end()
    if drawing_start is not None:
        yield "drawing", text[drawing_start:]
    elif cursor < len(text):
        yield "text", text[cursor:]


def strip_ass_tags_and_drawings(text: str, *, inline_placeholder: str = "") -> str:
    """Project rich ASS onto visible lyric text, optionally marking inline icons."""
    pieces = []
    readable = False
    for kind, raw in _ass_fragments(str(text or "")):
        if kind == "tag":
            continue
        if kind == "drawing":
            pieces.append(inline_placeholder)
        else:
            value = _ASS_ESCAPES[raw] if kind == "escape" else raw
            readable |= bool(value.strip())
            pieces.append(value)
    return "".join(pieces).strip() if readable else ""


def _only_ass_drawing(text):
    return not strip_ass_tags_and_drawings(text) and any(
        kind == "drawing" for kind, _ in _ass_fragments(text))


def _vertical_text(text, *, markup):
    """Separate visible graphemes, not the code points of an override or path."""
    from .graphemes import character_gaps
    if not markup or not has_ass_override_tags(text):
        compact = text.replace("\r", "").replace("\n", "")
        gaps = character_gaps(compact)
        return "\n".join(compact[a:b] for a, b in zip(gaps, gaps[1:]))
    result, pending = [], []
    for kind, raw in _ass_fragments(text):
        if kind == "tag":
            pending.append(raw)
            continue
        if kind == "escape" and _ASS_ESCAPES[raw] == "\n":
            continue
        if kind == "text":
            gaps = character_gaps(raw)
            cells = (raw[a:b] for a, b in zip(gaps, gaps[1:]))
        else:
            cells = (raw,)
        for cell in cells:
            if result:
                result.append("\n")
            result.extend(pending)
            pending.clear()
            result.append(cell)
    return "".join(result + pending)


_ASS_NUM = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)"
_ASS_POS = re.compile(rf"pos\s*\(\s*({_ASS_NUM})\s*,\s*({_ASS_NUM})\s*\)", re.I)
_ASS_MOVE = re.compile(rf"move\s*\(\s*({_ASS_NUM})\s*,\s*({_ASS_NUM})\s*,\s*"
                       rf"({_ASS_NUM})\s*,\s*({_ASS_NUM})(\s*,\s*{_ASS_NUM}\s*,\s*{_ASS_NUM})?\s*\)", re.I)


def _position_match(tag):
    token = tag.strip()
    match = _ASS_POS.fullmatch(token) or _ASS_MOVE.fullmatch(token)
    if match and all(math.isfinite(float(n)) for n in match.groups()[:4] if n):
        return match
    return None


def _first_anchor(*parts):
    for part in parts:
        for token in _ASS_TOKENS.finditer(part):
            if token[0].startswith("{"):
                for tag in _top_tags(token[0][1:-1]):
                    match = _position_match(tag)
                    if match:
                        return match
    return None


def _map_anchors(text, replace):
    """Rewrite only top-level positions/moves, never literal or transform text."""
    def block(match):
        raw = match[0]
        if not raw.startswith("{"):
            return raw
        tags = []
        for tag in _top_tags(raw[1:-1]):
            anchor = _position_match(tag)
            tags.append(replace(anchor) if anchor else "\\" + tag)
        inner = "".join(tags)
        return "{" + inner + "}" if inner else ""
    return _ASS_TOKENS.sub(block, text)


# A drawing's terminal \r restores the ASS Style table entry. Dynamic
# line paint (e.g. an L1 top colour) lives in overrides, not in that entry.
_STATIC_PAINT = re.compile(
    r"(?:[1-4]?c|[1-4]a|alpha|[xy]?bord|[xy]?shad|blur|be|fs(?:cx|cy|p)?|[bius])(?=[^a-z]|$)|fn",
    re.IGNORECASE,
)


def _line_paint(prefix, style_tags):
    return "".join(style_tags) + "".join(
        "\\" + tag for match in _ASS_TOKENS.finditer(prefix) if match[0].startswith("{")
        for tag in _top_tags(match[0][1:-1]) if _STATIC_PAINT.match(tag.lstrip()))


def _resume_paint_after_icons(text, prefix, style_tags):
    if r"\p" not in text or r"\r" not in text:
        return text
    paint = _line_paint(prefix, style_tags)
    if not paint:
        return text
    result = []
    following_lyric = False
    for kind, raw in reversed(list(_ass_fragments(text))):
        if kind == "drawing" and following_lyric:
            # Restore immediately after the reset; explicit later tags (e.g.
            # the next glyph's gradient colour) still take precedence.
            start = raw.rfind("{")
            if start >= 0 and raw.endswith("}"):
                tail = _top_tags(raw[start+1:-1])
                if (any(re.fullmatch(r"p\s*0", t.strip(), re.I) for t in tail)
                        and any(t.strip() == "r" for t in tail)):
                    raw = raw[:start] + "{" + "".join(
                        "\\" + t + (paint if t.strip() == "r" else "") for t in tail) + "}"
        if kind in ("text", "escape"):
            following_lyric = True
        result.append(raw)
    return "".join(reversed(result))


def _ass_prefix(value):
    value = str(value or "").strip()
    return (value if not value or value.startswith("{") else
            "{" + ("" if value.startswith("\\") else "\\") + value + "}")


def _px(number):
    digits = f"{number:.6f}".rstrip("0").rstrip(".")
    return "0" if digits == "-0" else digits


def _pos_tag(x, y):
    return fr"\pos({_px(x)},{_px(y)})"


def _fx_offset(entry, key):
    value = entry.get(key, 0)
    try:
        return float(value) if type(value) in (int, float) and math.isfinite(value) else 0.0
    except OverflowError:
        return 0.0


def has_ass_override_tags(text):
    """Return True when text contains at least one Aegisub-style {\\...} override block."""
    return bool(text and any(m[0].startswith("{") for m in _ASS_TOKENS.finditer(str(text))))


def strip_ass_override_tags(text):
    """Strip Aegisub {\\...} override blocks for plain-text SRT/fallback display."""
    if not text:
        return ''
    return _ASS_OVERRIDE_BLOCK_RE.sub('', str(text))


def escape_ass_dialogue_text(text):
    """Preserve real {\\...} ASS override blocks while escaping literal braces/backslashes."""
    raw = str(text or '')
    if not has_ass_override_tags(raw):
        return escape_text(raw)
    parts = []
    cursor = 0
    for match in _ASS_TOKENS.finditer(raw):
        if match.start() > cursor:
            parts.append(escape_text(raw[cursor:match.start()]))
        token = match[0]
        if token.startswith("{") or token in (r"\N", r"\n", r"\h"):
            parts.append(token)
        else:
            parts.append(escape_text(_ASS_ESCAPES[token]))
        cursor = match.end()
    if cursor < len(raw):
        parts.append(escape_text(raw[cursor:]))
    return ''.join(parts)


def _line_count(text, font_size, width):
    # Conservative display-width estimate; ASS WrapStyle=0 also wraps at render.
    columns = max(8, width / max(1, font_size))
    return sum(max(1, math.ceil(sum(1 if unicodedata.east_asian_width(c) in "WF" else .55
                                   for c in line) / columns)) for line in text.split("\n"))


def placement_options(project):
    height=project.video.get("height") or 1080
    tops=[v.box[1] for v in project.visuals if len(v.box)==4]
    roi=project.settings.get("roi")
    from .multi_roi import export_top
    region_top = export_top(project.settings)
    source_top = region_top if region_top is not None else (min(tops) if tops else (roi[1] if roi else height*.9))
    return dict(position=project.settings.get("subtitle_position","above_original"),
                height_percent=project.settings.get("subtitle_height_percent",80),source_top=source_top,
                horizontal_percent=project.settings.get("subtitle_horizontal_percent",50),
                custom_alignment=project.settings.get("subtitle_custom_alignment",2),
                vertical=project.settings.get("subtitle_vertical",False))


def layout_anchor(resolution=(1920,1080),font_size=None,position="bottom",height_percent=80,source_top=None,horizontal_percent=50,custom_alignment=2,vertical=False):
    width,height=map(int,resolution)
    size=int(font_size or max(20,round(height*.044)))
    outline=max(1,round(height/540));margin=max(20,round(height*.055))
    if position not in {"top","bottom","above_original","custom"}:
        raise ValueError('不支持的字幕位置选项')
    if not isinstance(height_percent,(int,float)) or not math.isfinite(height_percent) or not 5<=height_percent<=95:
        raise ValueError("自定义高度应为画面从上往下的 5%～95%")
    if not isinstance(horizontal_percent,(int,float)) or isinstance(horizontal_percent,bool) or not math.isfinite(horizontal_percent) or not 5<=horizontal_percent<=95:
        raise ValueError("水平位置应为画面从左往右的 5%～95%")
    if type(vertical) is not bool:raise ValueError('竖排选项设置无效。')
    if custom_alignment not in (2,8):raise ValueError('字幕对齐方式设置无效。')
    align_top=position=="top" or (position=="custom" and custom_alignment==8)
    if position=="top":base=margin
    elif position=="custom":base=height*height_percent/100
    elif position=="above_original":base=min(height-margin,(source_top if source_top is not None else height*.9)-max(12,height*.02))
    else:base=height-margin
    return dict(x=width*horizontal_percent/100,y=base,alignment=8 if align_top else 2,font_size=size)


def layout_entries(entries,resolution=(1920,1080),font_size=None,position="bottom",height_percent=80,source_top=None,horizontal_percent=50,custom_alignment=2,vertical=False, *, _ass_markup=True):
    """Faithful placement: overlapping cues retain the user's anchor and font."""
    anchor=layout_anchor(resolution,font_size,position,height_percent,source_top,horizontal_percent,custom_alignment,vertical)
    width,height=map(int,resolution);size=anchor['font_size']
    outline=max(1,round(height/540));margin=max(20,round(height*.055))
    align_top=anchor['alignment']==8
    active=[];result=[]
    for index,(start,end,text) in enumerate(sorted(entries,key=lambda e:(e[0],e[1]))):
        if not valid_time(start,end) or not text.strip():raise ValueError(f'第 {index + 1} 条字幕的时间或内容无效。')
        if vertical:
            text = _vertical_text(text, markup=_ass_markup)
        if round(end*100)<=round(start*100):raise ValueError('导出 ASS 时长不足 0.01 秒（被四舍五入为 0），请拉长该句时长。')
        active=[(b,y,block) for b,y,block in active if b>start+TIME_EPSILON]
        plain_for_measure = strip_ass_tags_and_drawings(text, inline_placeholder="口") if _ass_markup else text
        vector = _ass_markup and not plain_for_measure and _only_ass_drawing(text)
        block_height=math.ceil(_line_count(plain_for_measure,size,width*.87)*size*1.35)+outline*2+8
        block_extent=(math.ceil(size*1.35)+outline*2+8) if vertical else block_height
        # Overlap is valid subtitle timing, not permission to move the user's
        # text. Preview/export share the same anchor even when glyphs collide.
        x,y=anchor['x'],anchor['y']
        overflow=(y+block_height>height-margin if align_top else y-block_height<margin) or (vertical and x-block_extent/2<margin)
        if vector:
            overflow=False
        overlapping=bool(active)
        active.append((end,0,block_extent))
        result.append(dict(start=start,end=end,text=text,x=round(x),y=round(y),
                           alignment=8 if align_top else 2,font_size=size,overflow=overflow,overlapping=overlapping))
    return result


def render_ass(entries, resolution=(1920, 1080), font="Microsoft YaHei", font_size=None,
               position="bottom",height_percent=80,source_top=None,frame_index=None,horizontal_percent=50,custom_alignment=2,vertical=False):
    if frame_index is not None:
        entries=[(frame_index.ass_boundary(a),frame_index.ass_boundary(b),text) for a,b,text in entries]
    width, height = map(int, resolution)
    if width < 64 or height < 64 or width > 16384 or height > 16384:
        raise ValueError("视频分辨率无效。")
    size = int(font_size or max(20, round(height * .044)))
    if not 8 <= size <= height // 3 or any(c in font for c in ",\r\n"):
        raise ValueError("字体或字号无效。")
    outline = max(1, round(height / 540))
    margin = max(20, round(height * .055))
    rows = ["[Script Info]", "Title: Lyria ordinary subtitles", "ScriptType: v4.00+",
            "LyriaTextEscapes: word-joiner-v1",
            f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 0",
            "ScaledBorderAndShadow: yes", "YCbCr Matrix: TV.709", "", "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            f"Style: Chinese,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00101010,&H80000000,0,0,0,0,100,100,0,0,1,{outline},1,2,{round(width*.06)},{round(width*.06)},{margin},1", "", "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    for row in layout_entries(entries,resolution,size,position,height_percent,source_top,horizontal_percent,custom_alignment,vertical,_ass_markup=False):
        position_tag="{\\an"+str(row['alignment'])+"\\pos("+f"{row['x']},{row['y']}"+")}"
        rows.append(f"Dialogue: 0,{ass_time(row['start'])},{ass_time(row['end'])},Chinese,,0,0,0,,{position_tag}{escape_text(row['text'])}")
    return "\n".join(rows) + "\n"



def _project_ass_policy(project):
    """Select rich output without turning neighbouring literal imports into markup."""
    from .speakers import has_speaker_styles
    if has_speaker_styles(project):
        return True, set()  # Existing explicitly styled ASS authoring workflow.
    effects = project.settings.get("cue_ass_effects")
    effects = effects if isinstance(effects, dict) else {}
    authored, has_fx = set(), False
    for row in project.mappings:
        entry = effects.get(row.id)
        meaningful_entry = isinstance(entry, dict) and bool(
            str(entry.get("prefix_tags") or "").strip()
            or str(entry.get("effect") or "").strip()
            or int(entry.get("layer") or 0) != 0
            or float(entry.get("offset_x") or 0.0) != 0.0
            or float(entry.get("offset_y") or 0.0) != 0.0
        )
        has_fx |= meaningful_entry
        if row.text_override is not None and (has_ass_override_tags(row.text_override) or
                row.id.startswith("svg-") or isinstance(entry, dict)
                and str(entry.get("effect") or "").startswith("lyria-svg")):
            authored.add(row.id)
    rich = bool(authored) or has_fx
    # Direct callers of render_project_ass historically supplied rich ASS by
    # hand. Keep that opt-in behavior when there are no project effects; when
    # an effect enables rich file export, use the same policy in preview.
    return rich, ({row.id for row in project.mappings} - authored if rich else set())


def _apply_simultaneous_layout(rows, resolution, simultaneous_lines, lead_in_seconds):
    """Adjust vertical slots and collision-free lead-in times for 1-3 simultaneous lines."""
    try:
        n_lines = int(simultaneous_lines or 1)
    except (TypeError, ValueError):
        n_lines = 1
    if n_lines <= 1:
        return rows
    n_lines = min(3, max(2, n_lines))
    try:
        lead = max(0.0, min(5.0, float(lead_in_seconds if lead_in_seconds is not None else 1.5)))
    except (TypeError, ValueError):
        lead = 1.5
    slot_last_end = [0.0] * n_lines
    regular_idx = 0
    group_slots = {}
    for row in rows:
        if row.get('is_vector') or row.get('anchored_explicit'):
            continue
        if row.get('is_glow'):
            continue
        slot = regular_idx % n_lines
        regular_idx += 1
        fs = float(row.get('font_size') or 48)
        n_roles = len(row.get('content_roles') or ('main',))
        step = max(28, round(fs * (1.42 if n_roles == 1 else 2.25)))
        align = int(row.get('alignment') or 2)
        band = (align - 1) // 3  # 0: bottom, 1: middle, 2: top
        if band == 2:
            dy_slot = slot * step
        elif band == 1:
            dy_slot = (slot - (n_lines - 1) * 0.5) * step
        else:
            dy_slot = -(n_lines - 1 - slot) * step
        orig_start = float(row['start'])
        min_allowed = slot_last_end[slot] + 0.04 if slot_last_end[slot] > 0.0 else 0.0
        disp_start = max(min_allowed, orig_start - lead) if lead > 0.0 else orig_start
        if disp_start > orig_start:
            disp_start = orig_start
        slot_last_end[slot] = max(slot_last_end[slot], float(row['end']))
        row['effective_y'] = round(float(row['effective_y']) + dy_slot, 6)
        row['y'] = round(float(row['y']) + dy_slot, 6)
        row['display_start'] = disp_start
        row['lead_in_seconds'] = max(0.0, orig_start - disp_start)
        row['simultaneous_slot'] = slot
        group_slots[row['cue_id']] = (dy_slot, disp_start, slot)

    # Underlays precede the main glyphs in paint order. Resolve them only when
    # every parent has a slot, retaining any authored shadow offsets.
    for row in rows:
        if not row.get('is_glow') or row.get('is_vector') or row.get('anchored_explicit'):
            continue
        parent = str(row.get('effect') or '').removeprefix('lyria-glow:')
        if parent not in group_slots:
            continue
        dy_slot, disp_start, slot = group_slots[parent]
        row['effective_y'] = round(float(row['effective_y']) + dy_slot, 6)
        row['y'] = round(float(row['y']) + dy_slot, 6)
        row['lead_in_seconds'] = max(0.0, float(row['start']) - disp_start)
        row['display_start'] = disp_start
        row['simultaneous_slot'] = slot
    return rows


def project_layout_rows(project, frame_index=None, omitted_ids=(), *, content_mode=None, _literal_ids=None):
    """Shared style resolution for Qt preview and ASS export, stable cue identity."""
    from .speakers import style_for, speaker_name
    from .styles import project_profiles
    if _literal_ids is None:
        _, _literal_ids = _project_ass_policy(project)
    lookup = cue_content_lookup(project)
    mode = resolve_content_mode(project, content_mode)
    options = placement_options(project)
    profiles=project_profiles(project)
    resolution=(project.video.get('width',1920) or 1920,project.video.get('height',1080) or 1080)
    effects=project.settings.get('cue_ass_effects')
    if not isinstance(effects,dict): effects={}
    rows=[]
    for mapping in sorted(project.mappings,key=lambda m:(m.start if m.start is not None else float('inf'),m.end if m.end is not None else float('inf'))):
        text=mapping_text(project,mapping,lookup["text"])
        if mapping.id in omitted_ids or mapping.ignored or not valid_time(mapping.start,mapping.end) or not text.strip():continue
        a,b=mapping.start,mapping.end
        if frame_index is not None:a,b=frame_index.ass_boundary(a),frame_index.ass_boundary(b)
        style=style_for(project,mapping,profiles=profiles)
        if style['size']>resolution[1]//3:raise ValueError('字幕字号超过画面高度的三分之一，请缩小字号。')
        configured_styles=project.settings.get('subtitle_styles')
        uses_default_profile=bool(not mapping.style_id and not mapping.speaker_style and isinstance(configured_styles,dict) and 'default' in configured_styles)
        markup = mapping.id not in _literal_ids
        entry = effects.get(mapping.id)
        if not isinstance(entry, dict): entry = {}
        prefix = _ass_prefix(entry.get("prefix_tags"))
        vector = mapping.id.startswith('svg-') or _effect(lookup, mapping).startswith('lyria-svg') or (
            markup and _only_ass_drawing(prefix + text))
        source, main = _cue_parts(project, mapping, lookup)
        roles = ('main',) if vector or mode == 'main' else _ordered_roles(source, main, mode)
        if not roles:
            continue
        parts = {'main': text, 'source': source}
        # Measure both rows at their shared anchor. Keep each language independent
        # so the encoder can escape the original and preserve authored main-track FX.
        measure = '\n'.join(parts[role] for role in roles)
        layout_text = prefix + measure if markup else measure
        row=layout_entries([(a,b,layout_text)],resolution,style['size'],**options,_ass_markup=markup)[0]
        display_main = strip_ass_tags_and_drawings(text, inline_placeholder='[图形]') if markup else main
        display = {'source': source, 'main': display_main}
        if options['vertical']:
            text = _vertical_text(text, markup=markup)
            source = _vertical_text(source, markup=False)
            display = {k: _vertical_text(v, markup=False) for k, v in display.items()}
        row.update(text=text, original_text=source, content_roles=roles,
                   display_text='' if vector else '\n'.join(display[role] for role in roles))
        anchor = _first_anchor(prefix, text if markup else "")
        anchored_explicit = anchor is not None
        x, y = (map(float, anchor.groups()[:2]) if anchor and anchor.re is _ASS_POS else
                (row["x"], row["y"]))
        layer = entry.get("layer", 0)
        effect = str(entry.get("effect") or "")
        row.update(effective_x=round(x + _fx_offset(entry, "offset_x"), 6),
                   effective_y=round(y + _fx_offset(entry, "offset_y"), 6),
                   anchored_explicit=anchored_explicit,
                   layer=layer if type(layer) is int and layer >= 0 else 0, effect=effect,
                   is_vector=vector, is_glow=effect.startswith("lyria-glow:"))
        row.update(cue_id=mapping.id,speaker_name=speaker_name(project,mapping),style=style,
                   style_id=mapping.style_id, style_overrides=dict(mapping.style_overrides),
                   uses_default_profile=uses_default_profile)
        rows.append(row)
    return _apply_simultaneous_layout(
        rows,
        resolution,
        project.settings.get('simultaneous_lines', 1),
        project.settings.get('karaoke_lead_in_seconds', 1.5),
    )


def render_project_ass(project, frame_index=None, omitted_ids=(), *, content_mode=None, _literal_ids=None, measure_width=None, _preview_cue_tags=False):
    from .styles import profile_to_ass_style, project_profiles
    from . import karaoke as karaoke_mod
    resolution=(project.video.get('width',1920) or 1920,project.video.get('height',1080) or 1080)
    k_mode = str(project.settings.get('karaoke_export_mode') or 'off')
    if k_mode not in ('off', 'inline_kf', 'furigana_dual', 'aegisub_templater'):
        k_mode = 'off'
    k_tag = str(project.settings.get('karaoke_tag') or 'kf')
    if k_tag not in ('kf', 'k', 'ko'):
        k_tag = 'kf'
    k_per_mora = bool(project.settings.get('karaoke_per_mora', False))
    mappings_by_id = {m.id: m for m in project.mappings}
    body=render_ass([],resolution,project.settings.get('font','Microsoft YaHei'),project.settings.get('font_size'),**placement_options(project))
    if _literal_ids is None:
        _, _literal_ids = _project_ass_policy(project)
    laid=project_layout_rows(project,frame_index,omitted_ids,content_mode=content_mode,_literal_ids=_literal_ids)
    profiles=project_profiles(project)
    effects_map=project.settings.get('cue_ass_effects',{})
    if not isinstance(effects_map,dict):effects_map={}
    style_lines=[];events=[];names={};used_names=set();detached={}
    actor_names={};used_actors=set()
    aliases={'format':'lyria-identity-aliases-v2','actors':{},'styles':{}}
    def safe_field(value):
        return ' '.join(value.splitlines()).strip().replace(',', '，').replace('\\','＼').replace('{','｛').replace('}','｝')
    def unique_alias(proposed, used):
        proposed=safe_field(proposed) or 'Unnamed';name=proposed[:80];number=2
        while name.casefold() in used:
            suffix=' ('+str(number)+')';number+=1
            name=proposed[:80-len(suffix)]+suffix
        used.add(name.casefold())
        return name
    def register(identity, proposed, style_or_profile):
        name=unique_alias(proposed,used_names);names[identity]=name
        aliases['styles'][name]={'id':identity,'name':proposed}
        profile = style_or_profile if isinstance(style_or_profile, dict) and 'style' in style_or_profile else {'name': proposed, 'style': style_or_profile}
        ass_style = profile_to_ass_style(profile, name=name, resolution=resolution)
        if k_mode != 'off' and ass_style.secondary_colour.upper() == ass_style.primary_colour.upper():
            ass_style.secondary_colour = "&H009B7CE8"
        style_lines.append(ass_style.to_ass_line())
        return name
    for identity,profile in profiles.items():
        register(identity, profile['name'], profile)
    for row in laid:
        if row['style_id']:
            name=names[row['style_id']]
        elif row.get('uses_default_profile') and 'default' in names:
            name=names['default']
        else:
            key=tuple(sorted(row['style'].items()))
            if key not in detached:
                number=len(detached)
                while 'detached-'+str(number) in names:number+=1
                detached[key]=register('detached-'+str(number), '个人样式 '+str(len(detached)+1), row['style'])
            name=detached[key]
        actor = row['speaker_name']
        if actor:
            if actor not in actor_names:
                alias = unique_alias(actor, used_actors)
                actor_names[actor] = alias
                aliases['actors'][alias] = {'name': actor}
            actor = actor_names[actor]
        overrides=row['style_overrides'] if (row['style_id'] or row.get('uses_default_profile')) else {}
        tags=[]
        for key,value in overrides.items():
            if key=='font': tags.append('\\fn'+value)
            elif key=='size': tags.append('\\fs'+str(value))
            elif key=='color': tags.append('\\c&H'+value[5:7]+value[3:5]+value[1:3]+'&')
            elif key in ('bold','italic'): tags.append(('\\b' if key=='bold' else '\\i')+('1' if value else '0'))
        cue_fx=effects_map.get(row['cue_id'],{})
        if not isinstance(cue_fx,dict):cue_fx={}
        layer=row['layer']
        effect_col=safe_field(row['effect'])
        if _preview_cue_tags and not effect_col.startswith('lyria-glow:'):
            cid_tag = safe_field(f"lyria-cue:{row['cue_id']}")
            effect_col = f"{cid_tag};{effect_col}" if effect_col else cid_tag
        prefix=_ass_prefix(cue_fx.get('prefix_tags'))
        raw=row['text']
        markup=row['cue_id'] not in _literal_ids
        roles = row['content_roles']
        paint = _line_paint(prefix, tags)
        sub_size = max(14, round(row['font_size'] * 0.78))
        smaller = fr"\fs{sub_size}"
        if markup:
            bottom_main = len(roles) == 2 and roles[1] == 'main'
            raw = _resume_paint_after_icons(raw, '', [paint + (smaller if bottom_main else '')])
        anchor=_first_anchor(prefix, raw if markup else "")
        if anchor is None:
            tags[:0]=[fr"\an{row['alignment']}", _pos_tag(row['effective_x'],row['effective_y'])]
        else:
            # ASS position/motion is line-global: emit only the first effective
            # anchor. Stored base positions and glow offsets remain independent.
            dx,dy=_fx_offset(cue_fx,'offset_x'),_fx_offset(cue_fx,'offset_y')
            emitted=False
            def place(match):
                nonlocal emitted
                if emitted: return ""
                emitted=True
                if match.re is _ASS_POS: return _pos_tag(row['effective_x'],row['effective_y'])
                if not (dx or dy): return "\\" + match[0]
                x1,y1,x2,y2=map(float,match.groups()[:4])
                return fr"\move({_px(x1+dx)},{_px(y1+dy)},{_px(x2+dx)},{_px(y2+dy)}{match[5] or ''})"
            prefix=_map_anchors(prefix,place)
            if markup: raw=_map_anchors(raw,place)
        tag=("{"+"".join(tags)+"}" if tags else "")+prefix
        content=escape_ass_dialogue_text(raw) if markup else escape_text(raw)
        values = {'main': content, 'source': escape_text(row['original_text'])}
        cue_obj = mappings_by_id.get(row['cue_id'])
        cue_units = getattr(cue_obj, 'karaoke_units', ()) if cue_obj is not None else ()
        clipped_units = []
        if k_mode != 'off' and cue_units and not row.get('is_vector') and not row.get('is_glow'):
            try:
                clipped_units = karaoke_mod.clip_karaoke_units(list(cue_units), row['start'], row['end'])
            except Exception:
                clipped_units = []
        disp_start = float(row.get('display_start', row['start']))
        lead_cs = round(max(0.0, float(row['start']) - disp_start) * 100)
        lead_prefix = f"{{\\k{lead_cs}}}" if lead_cs > 0 else ""
        k_target = None
        if clipped_units:
            src_plain = row['original_text'].strip()
            main_plain = (strip_ass_tags_and_drawings(raw) if markup else raw).strip()
            rebound_src = karaoke_mod.rebind_karaoke_surface_whitespace(clipped_units, src_plain) if src_plain else None
            rebound_main = karaoke_mod.rebind_karaoke_surface_whitespace(clipped_units, main_plain) if main_plain else None
            if rebound_src is not None and rebound_main is None:
                if 'source' in roles:
                    k_target = 'source'
                    clipped_units = rebound_src
            elif rebound_main is not None and rebound_src is None:
                if 'main' in roles:
                    k_target = 'main'
                    clipped_units = rebound_main
            elif rebound_src is not None and rebound_main is not None:
                if 'source' in roles and src_plain:
                    k_target = 'source'
                    clipped_units = rebound_src
                elif 'main' in roles:
                    k_target = 'main'
                    clipped_units = rebound_main
        if clipped_units and k_target is not None:
            if k_mode == 'furigana_dual' and not any('\n' in u['text'] or '\r' in u['text'] for u in clipped_units):
                f_size = float(row['font_size'])
                ruby_sz = max(10.0, round(f_size * 0.48, 2))
                ruby_gp = max(2.0, round(f_size * 0.08, 2))
                spec = {
                    'name': name,
                    'font_size': f_size,
                    'ruby_size': ruby_sz,
                    'ruby_gap': ruby_gp,
                }
                f_name = row['style'].get('font', 'Microsoft YaHei')
                f_bold = bool(row['style'].get('bold'))
                f_italic = bool(row['style'].get('italic'))
                def _mw(txt, px, fn=f_name, bld=f_bold, itl=f_italic):
                    try:
                        val = measure_width(txt, px, fn, bld, itl)
                    except TypeError:
                        val = measure_width(txt, px)
                    return karaoke_mod._approx_width(txt, px) if val is None else val
                align_val = int(row['alignment'] or 2)
                eff_x = float(row['effective_x'])
                eff_y = float(row['effective_y'])
                row_band = (align_val - 1) // 3  # 0 bottom (\an1-3), 1 middle (\an4-6), 2 top (\an7-9)
                dual_block = f_size + ruby_sz + ruby_gp
                sub_line_step = max(20.0, round(sub_size * 1.38, 2))
                other_roles = [r for r in roles if r != k_target and values[r]]
                k_first = (roles[0] == k_target)
                if not other_roles:
                    dual_anchor_y = eff_y
                    sub_y = eff_y
                elif row_band == 0:  # Bottom-anchored (\an1/2/3): upper line sits above eff_y
                    if k_first:
                        sub_y = eff_y
                        dual_anchor_y = eff_y - sub_line_step
                    else:
                        dual_anchor_y = eff_y
                        sub_y = eff_y - dual_block - max(6.0, round(sub_size * 0.22, 2))
                elif row_band == 2:  # Top-anchored (\an7/8/9): upper line starts at eff_y, lower sits below
                    if k_first:
                        dual_anchor_y = eff_y
                        sub_y = eff_y + dual_block + max(6.0, round(sub_size * 0.22, 2))
                    else:
                        sub_y = eff_y
                        dual_anchor_y = eff_y + sub_line_step
                else:  # Middle-anchored (\an4/5/6): stack symmetrically around eff_y
                    half_gap = max(4.0, round(sub_size * 0.15, 2))
                    total_h = dual_block + sub_line_step + half_gap
                    top_edge = eff_y - total_h * 0.5
                    if k_first:
                        dual_anchor_y = top_edge + dual_block * 0.5
                        sub_y = top_edge + dual_block + half_gap + sub_line_step * 0.5
                    else:
                        sub_y = top_edge + sub_line_step * 0.5
                        dual_anchor_y = top_edge + sub_line_step + half_gap + dual_block * 0.5
                base_margin_v = max(8, round(resolution[1] * 0.05))
                extra_fx = ("".join(tags) if tags else "") + prefix
                ev_main, ev_ruby = karaoke_mod.render_ass_dual_furigana_events(
                    clipped_units, spec, resolution,
                    line_start=row['start'], line_end=row['end'],
                    margin_v=base_margin_v, align=align_val,
                    measure_width=_mw if measure_width is not None else None, tag=k_tag,
                    anchor_x=eff_x, anchor_y=dual_anchor_y, extra_tags=extra_fx,
                )
                m_text = ev_main.text
                r_text = ev_ruby.text
                if lead_cs > 0:
                    if m_text.startswith('{') and '}' in m_text:
                        idx_b = m_text.find('}') + 1
                        m_text = m_text[:idx_b] + lead_prefix + m_text[idx_b:]
                    else:
                        m_text = lead_prefix + m_text
                    if r_text.startswith('{') and '}' in r_text:
                        idx_b = r_text.find('}') + 1
                        r_text = r_text[:idx_b] + lead_prefix + r_text[idx_b:]
                    else:
                        r_text = lead_prefix + r_text
                events.append(f"Dialogue: {max(layer, ev_main.layer)},{ass_time(disp_start)},{ass_time(ev_main.end)},{name},{actor},0,0,0,{effect_col},{m_text}")
                events.append(f"Dialogue: {max(layer + 1, ev_ruby.layer)},{ass_time(disp_start)},{ass_time(ev_ruby.end)},{name},{actor},0,0,0,{effect_col},{r_text}")
                if other_roles:
                    clean_sub_extra = karaoke_mod._sanitize_dual_extra_tags(extra_fx)
                    sub_head = f"{{\\an{align_val}\\pos({_px(eff_x)},{_px(sub_y)}){clean_sub_extra}{paint}{smaller}}}"
                    sub_line = sub_head + values[other_roles[0]]
                    events.append(f"Dialogue: {layer},{ass_time(disp_start)},{ass_time(row['end'])},{name},{actor},0,0,0,{effect_col},{sub_line}")
                continue
            values[k_target] = lead_prefix + karaoke_mod.render_ass_inline_karaoke(
                clipped_units, tag=k_tag, line_start=row['start'], line_end=row['end']
            )
            if k_mode == 'aegisub_templater':
                tmpl_body = lead_prefix + karaoke_mod.render_ass_aegisub_templater(
                    clipped_units, tag=k_tag, per_mora=k_per_mora, line_start=row['start'], line_end=row['end']
                )
                events.append(f"Comment: {layer},{ass_time(disp_start)},{ass_time(row['end'])},{name},{actor},0,0,0,karaoke,{tmpl_body}")
        content = values[roles[0]]
        if len(roles) == 2:
            reset = "{\\r" + name + paint + smaller + "}"
            content += r"\N" + reset + values[roles[1]]
        events.append(f"Dialogue: {layer},{ass_time(disp_start)},{ass_time(row['end'])},{name},{actor},0,0,0,{effect_col},{tag}{content}")
    # Replace the one default declaration, preserving the shared header/format.
    body='\n'.join(line for line in body.splitlines() if not line.startswith('Style: '))+'\n'
    # Standard renderers ignore this Script Info key. Lyria uses it to recover
    # original names and distinct IDs without interpreting any text as code.
    metadata=json.dumps(aliases,ensure_ascii=True,separators=(',',':'))
    body=body.replace('[Script Info]\n','[Script Info]\nLyriaIdentityAliases: '+metadata+'\n',1)
    return body.replace('\n\n[Events]', '\n'+'\n'.join(style_lines)+'\n\n[Events]')+'\n'.join(events)+'\n'

def missing_time_rows(project):
    duration=project.video.get('duration')
    return [{'id':m.id,'text':mapping_text(project,m),'reason':
             '缺少合法起止时间' if not valid_time(m.start,m.end) else '时间超出视频范围'}
            for m in project.mappings if not valid_time(m.start,m.end) or _exceeds_video_duration(m.end,duration)]


def partial_export_problems(project):
    # Only time omissions are authorized. ID validity and full original text coverage
    # still have to pass, including split fragments that are being skipped.
    omitted={r['id'] for r in missing_time_rows(project)}
    allowed={i+'：'+reason for i in omitted for reason in ('缺少合法视觉时间','时间超出视频')}
    problems=[p for p in validate_project(project,draft=True) if p not in allowed]
    if len(omitted)==len(project.mappings):problems.append('所有字幕均未设置有效起止时间，无法导出')
    return problems


def _timestamp_units(stamp, units_per_second):
    if not math.isfinite(stamp) or stamp < 0:
        raise ValueError("字幕时间无效。")
    return max(0, int((Decimal(str(stamp)) * units_per_second).quantize(Decimal("1"), rounding=ROUND_HALF_UP)))


def _frame_boundary(index, stamp, units):
    """Choose a timestamp that activates on the same decoded frame, if representable."""
    pos=bisect_left(index.stamps,stamp-TIME_EPSILON)
    upper=index.stamps[pos] if pos<len(index.stamps) else index.duration
    lower=index.stamps[pos-1] if pos else -1
    high=math.floor((upper+TIME_EPSILON)*units)
    low=max(0,math.floor((lower+TIME_EPSILON)*units)+1)
    if low>high:raise ValueError('当前字幕格式的时间精度不足以区分该帧边界，请微调起止时间或改导 ASS/SRT。')
    return max(low,min(high,_timestamp_units(stamp,units)))/units


def render_srt(entries, *, plain=False):
    """SRT stores start and exclusive end to millisecond precision."""
    def stamp(value):
        ms = _timestamp_units(value, 1000)
        hours, rem = divmod(ms, 3600000)
        minutes, rem = divmod(rem, 60000)
        seconds, milli = divmod(rem, 1000)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d},{milli:03d}"
    rows = []
    for n, (start, end, text) in enumerate(sorted(entries, key=lambda e: (e[0], e[1])), 1):
        # Project entries have already been projected to plain text according
        # to each cue's markup policy. Do not reinterpret literal lyric bytes.
        clean_text = text.strip() if plain else strip_ass_override_tags(text).strip()
        if not valid_time(start, end) or not clean_text:
            raise ValueError("SRT 字幕时间或正文无效。")
        if _timestamp_units(end, 1000) <= _timestamp_units(start, 1000):
            raise ValueError('导出 SRT 时长不足 1 毫秒，请拉长该句时长。')
        rows.append(f"{n}\n{stamp(start)} --> {stamp(end)}\n{clean_text}")
    return "\n\n".join(rows) + "\n"


def render_lrc(entries):
    """Standard line LRC stores a start timestamp only; it cannot encode cue ends."""
    rows = []
    for start, end, text in sorted(entries, key=lambda e: (e[0], e[1])):
        if not valid_time(start, end) or not text.strip():
            raise ValueError("LRC 歌词时间或正文无效。")
        cs = _timestamp_units(start, 100)
        minutes, rem = divmod(cs, 6000)
        seconds, hundredths = divmod(rem, 100)
        # Multi-line subtitles stay one timed lyric line, avoiding untimed lines.
        one_line = " ".join(text.replace("\r", "\n").splitlines()).strip()
        rows.append(f"[{minutes:02d}:{seconds:02d}.{hundredths:02d}]{one_line}")
    return "\n".join(rows) + "\n"


CONTENT_MODES = ('bilingual_source_first', 'bilingual_trans_first', 'main', 'source_only')
# Legacy SRT callers may still use this order or pass srt_mode explicitly.
SRT_MODES = ('main', 'bilingual_trans_first', 'bilingual_source_first', 'source_only')


def resolve_content_mode(project, content_mode=None):
    mode = content_mode if content_mode is not None else project.settings.get('subtitle_content_mode')
    if mode is None:
        from .capsule_pairing import KEY
        groups = (project.settings.get(KEY) or {}).get('groups', ())
        if any(g.get('piece_ids') for g in groups):
            mode = 'bilingual_source_first'
        elif (str(project.settings.get('karaoke_export_mode') or 'off') != 'off'
              and any(getattr(m, 'karaoke_units', ()) and m.translation_ids
                      and any(not lid.startswith('ocr-source-') for lid in m.lyric_ids)
                      for m in project.mappings)):
            mode = 'bilingual_source_first'
        else:
            mode = 'main'
    if mode not in CONTENT_MODES:
        raise ValueError('不支持的字幕导出内容模式。')
    return mode


def cue_content_lookup(project):
    """Build once per snapshot. No lookups are cached on the live project."""
    from . import capsule_pairing
    from .ocr_source_pairing import LINKS, source_links
    translations = {t.id: t for t in project.translations}
    saved = project.settings.get(capsule_pairing.KEY) or {}
    effects = project.settings.get('cue_ass_effects')
    rich, literals = _project_ass_policy(project)
    return {
        'translations': translations, 'text': {i: t.text for i, t in translations.items()},
        'lyrics': {l.id: l for l in project.lyrics}, 'rows': {m.id: m for m in project.mappings},
        'links': source_links(project) if project.settings.get(LINKS) else {},
        'before': {g['cue_id']: g['before'] for g in saved.get('groups', ())
                   if isinstance(g.get('before'), dict)},
        'effects': effects if isinstance(effects, dict) else {},
        'rich': rich, 'literals': literals,
    }


def _effect(lookup, mapping):
    value = lookup['effects'].get(mapping.id)
    return str(value.get('effect') or '') if isinstance(value, dict) else ''


def _source_for_cue(project, mapping, lookup):
    from .capsule_pairing import source_text_for_mapping
    from .ocr_source_pairing import source_text, link_ids
    from .translation_pairing_draft import legacy_origin_spans
    lyrics = lookup['lyrics']
    effect = _effect(lookup, mapping)
    if effect.startswith('lyria-glow:'):
        parent = lookup['rows'].get(effect.partition(':')[2])
        if parent is not None:
            mapping = parent
    real_ids = [i for i in mapping.lyric_ids if i in lyrics and not i.startswith('ocr-source-')]
    edited = any(lyrics[i].subtitle_metadata.get('cue_source_edit') for i in real_ids)
    # A main source cue may have been edited before pairing. For such rows
    # the original-line snapshot, not today's translated override, is authoritative.
    old = lookup['before'].get(mapping.id, {})
    if not edited and (mapping.text_role != 'translation' or
            (old.get('text_role', 'translation') != 'translation' and old.get('text_override') is not None)):
        saved = source_text_for_mapping(project, mapping, lyrics=lyrics, before=lookup['before'])
        if saved:
            return saved.strip()
    ids = []
    if not edited and lookup['links']:
        for tid in mapping.translation_ids:
            # OCR pairing may reference a slice rather than its imported root.
            try:
                roots = [r for r, _, _ in legacy_origin_spans(tid, lookup['translations'])]
            except (KeyError, ValueError, TypeError, RecursionError):
                roots = []
            for key in dict.fromkeys((tid, *roots)):
                ids.extend(link_ids(lookup['links'].get(key)))
    ids = list(dict.fromkeys(i for i in ids if i in lyrics and not i.startswith('ocr-source-'))) or real_ids
    separator = '\n' if edited else ' '
    return separator.join(t for i in ids if (t := (lyrics[i].text if lyrics[i].subtitle_metadata.get('cue_source_edit')
                                                  else source_text(project, lyrics[i])).strip()))


def _cue_parts(project, mapping, lookup, inline_placeholder=''):
    raw = mapping_text(project, mapping, lookup['text'])
    markup = lookup['rich'] and mapping.id not in lookup['literals']
    primary = strip_ass_tags_and_drawings(raw, inline_placeholder=inline_placeholder) if markup else raw.strip()
    source = _source_for_cue(project, mapping, lookup)
    # Original-only rows are one text, not a translation paired with itself.
    if mapping.text_role != 'translation' and (not source or source == raw.strip()):
        source = primary
    return source, primary


def resolve_cue_bilingual_parts(project, mapping, *, lookup=None):
    """Return the visible original and main text, without drawing coordinates or generated tags."""
    return _cue_parts(project, mapping, lookup if lookup is not None else cue_content_lookup(project))


def enable_bilingual_default(project):
    if 'subtitle_content_mode' in project.settings:
        return
    lookup = cue_content_lookup(project)
    if any(row.text_role == 'translation' and _source_for_cue(project, row, lookup)
           for row in project.mappings):
        project.settings['subtitle_content_mode'] = 'bilingual_source_first'


def _ordered_roles(source, main, mode):
    if mode == 'main':
        return ('main',) if main else ()
    if mode == 'source_only':
        return (('main',) if main == source else ('source',)) if source else ()
    if not source or source == main:
        return ('main',) if main else ()
    if not main:
        return ('source',)
    return ('main', 'source') if mode == 'bilingual_trans_first' else ('source', 'main')


def _graphic_layer(mapping, lookup, raw):
    effect = _effect(lookup, mapping)
    return (mapping.id.startswith('svg-') or effect.startswith('lyria-svg') or
            lookup['rich'] and mapping.id not in lookup['literals'] and _only_ass_drawing(raw))


def cue_display_text(project, mapping, content_mode=None, *, lookup=None, separator='\n', inline_placeholder=''):
    """Plain subtitle event shared by preview, SRT and LRC. FX remain visual layers in ASS."""
    mode = resolve_content_mode(project, content_mode)
    if lookup is None:
        lookup = cue_content_lookup(project)
    effect = _effect(lookup, mapping)
    if mapping.id.startswith('glow-') or effect.startswith('lyria-glow') or _graphic_layer(
            mapping, lookup, mapping_text(project, mapping, lookup['text'])):
        return ''
    source, main = _cue_parts(project, mapping, lookup, inline_placeholder)
    return separator.join(source if role == 'source' else main for role in _ordered_roles(source, main, mode))


def srt_entry_text(project, mapping, srt_mode='main', *, translations_lookup=None, lyrics_lookup=None):
    """Backwards-compatible single-cue entry; bulk callers can share cue_content_lookup."""
    lookup = cue_content_lookup(project)
    if translations_lookup is not None:
        lookup['text'] = translations_lookup
    if lyrics_lookup is not None:
        # The historical keyword takes id -> text, not Lyric records.
        # Preserve optional supplied values without changing the original model.
        from dataclasses import replace
        lookup['lyrics'] = {i: replace(l, text=lyrics_lookup[i]) for i,l in lookup['lyrics'].items()
                            if i in lyrics_lookup}
    return cue_display_text(project, mapping, srt_mode, lookup=lookup)


def export_project(project, path, overwrite=False, draft=False, skip_missing_times=False, frame_index=None, *, content_mode=None, srt_mode=None, srt_bom=True, measure_width=None):
    omitted=missing_time_rows(project) if skip_missing_times else []
    if skip_missing_times:draft=True
    problems = partial_export_problems(project) if skip_missing_times else validate_project(project,draft=draft)
    if problems:
        raise ValueError("导出校验未通过：\n" + "\n".join(problems[:30]))
    omitted_ids={r['id'] for r in omitted}
    fmt=Path(path).suffix.casefold()
    if fmt not in ('.ass','.srt','.lrc'):
        raise ValueError('字幕输出请使用 .ass、.srt 或 .lrc 扩展名。')
    requested = srt_mode if fmt == '.srt' and content_mode is None else content_mode
    mode = resolve_content_mode(project, requested)
    if fmt == '.srt' and type(srt_bom) is not bool:
        raise ValueError('SRT 编码选项无效。')
    lookup = cue_content_lookup(project)
    entries = []
    for m in project.mappings:
        if m.id in omitted_ids or m.ignored:
            continue
        raw = mapping_text(project, m, lookup['text'])
        if fmt == '.ass':
            if mode == 'source_only' and not (_source_for_cue(project, m, lookup) or _graphic_layer(m, lookup, raw)):
                continue
            text = raw
        else:
            text = cue_display_text(project, m, mode, lookup=lookup, separator=' / ' if fmt == '.lrc' else '\n')
        if text.strip():
            entries.append((m.start, m.end, text))
    if not entries:
        raise ValueError('当前工程缺少可导出的原文歌词或字幕正文。')
    text_encoding = 'utf-8-sig' if (fmt != '.srt' or srt_bom) else 'utf-8'
    if fmt == '.ass' and frame_index is None and project.inputs.get('video') and Path(project.inputs['video']).is_file():
        from .frames import FrameIndex
        from .vision import Video
        frame_index=FrameIndex.build(Video(project.inputs['video']))
    if fmt == '.ass':
        rich, literal_ids = _project_ass_policy(project)
        k_mode = str(project.settings.get('karaoke_export_mode') or 'off')
        has_karaoke = k_mode != 'off' and any(getattr(m, 'karaoke_units', ()) for m in project.mappings)
        sim_lines = int(project.settings.get('simultaneous_lines') or 1)
        if rich or mode != 'main' or has_karaoke or sim_lines > 1:
            if not rich:
                literal_ids = set(lookup['rows'])
            body = render_project_ass(project, frame_index=frame_index, omitted_ids=omitted_ids,
                                      content_mode=mode, _literal_ids=literal_ids, measure_width=measure_width)
        else:
            body = render_ass(entries, (project.video.get("width") or 1920, project.video.get("height") or 1080),
                              project.settings.get("font", "Microsoft YaHei"), project.settings.get("font_size"),
                              **placement_options(project),frame_index=frame_index)
    elif fmt == '.srt':
        timed=[(_frame_boundary(frame_index,a,1000),_frame_boundary(frame_index,b,1000),t) for a,b,t in entries] if frame_index else entries
        body=render_srt(timed, plain=True)
    else:
        timed=[(_frame_boundary(frame_index,a,100),b,t) for a,b,t in entries] if frame_index else entries
        body=render_lrc(timed)
    if draft and fmt == '.ass':
        body=body.replace('Title: Lyria ordinary subtitles','Title: Lyria UNREVIEWED DRAFT')
        body=body.replace('[Script Info]','[Script Info]\n; 初稿字幕：部分时间轴或文本尚未最终确认')
    if omitted:
        report=Path(path).with_name(Path(path).stem+'_遗漏清单.json')
        # Validate both targets before writing either; source materials remain protected.
        protect_output(path,protected_project_inputs(project));protect_output(report,protected_project_inputs(project))
        if Path(path).exists() and not overwrite:raise FileExistsError('目标文件已存在，请更换文件名或确认覆盖。')
        if report.exists() and not overwrite:raise FileExistsError('同目录下的遗漏清单文件已存在，请更换导出文件名。')
        if fmt == '.ass':body=body.replace('[Script Info]',f'[Script Info]\n; 部分导出：跳过 {len(omitted)} 条，详见同目录遗漏清单')
        _write_partial_export(path,body,report,{'exported_count':len(entries),'skipped_count':len(omitted),'omitted':omitted,
                    'note':'本次导出已跳过缺少有效时间的句子，原工程中的全部字幕仍完整保留。'},protected_project_inputs(project),overwrite,encoding=text_encoding)
        return omitted
    if fmt == '.ass':write_ass(path, body, protected_project_inputs(project), overwrite)
    else:write_text_subtitle(path, body, protected_project_inputs(project), overwrite, encoding=text_encoding)
    return omitted


def _write_partial_export(path, body, report, report_data, inputs, overwrite, encoding='utf-8-sig'):
    """Stage both outputs and roll back a failed pair installation.

    Two filesystem names cannot be replaced atomically as a group. Do not claim
    otherwise: staging errors change neither target; an installation error
    restores already replaced targets. If restoration itself is denied, keep
    the exact old snapshots and tell the user where to recover them.
    """
    from .storage import atomic_json
    inputs=tuple(inputs)
    targets=[protect_output(path,inputs),protect_output(report,inputs)]
    for target in targets:
        if target.exists() and not overwrite:raise FileExistsError('目标文件或遗漏清单已存在，请更换导出文件名。')
    targets[0].parent.mkdir(parents=True,exist_ok=True)
    staging=Path(tempfile.mkdtemp(prefix='.lyria-export-',dir=targets[0].parent))
    installed=[];originals={};keep_recovery=False
    try:
        # User-controlled basenames must never collide with recovery snapshots.
        for directory in ('new','originals','restore'):(staging/directory).mkdir()
        staged_subtitle=staging/'new'/('subtitle'+targets[0].suffix)
        staged_report=staging/'new'/'omissions.json'
        if targets[0].suffix.casefold()=='.ass':write_ass(staged_subtitle,body,inputs)
        else:write_text_subtitle(staged_subtitle,body,inputs,encoding=encoding)
        atomic_json(staged_report,report_data,inputs)
        for n,target in enumerate(targets):
            protect_output(target,inputs)
            if target.exists():
                if not overwrite:raise FileExistsError('目标文件或遗漏清单已存在，请更换导出文件名。')
                backup=staging/'originals'/(str(n)+target.suffix)
                shutil.copyfile(target,backup)
                originals[target]=backup
            else:originals[target]=None
        try:
            for staged,target in zip((staged_subtitle,staged_report),targets):
                protect_output(target,inputs)
                if target.exists() and originals[target] is None:
                    raise FileExistsError('导出期间同名文件被其他程序创建，已停止写入以避免误覆盖。')
                os.replace(staged,target)
                installed.append(target)
        except (OSError,ValueError) as error:
            failed=[]
            for target in reversed(installed):
                try:
                    backup=originals[target]
                    if backup is None:target.unlink(missing_ok=True)
                    else:
                        # Preserve the original backup if the recovery replace
                        # fails too (for example a Windows sharing lock).
                        restore=staging/'restore'/str(targets.index(target))
                        shutil.copyfile(backup,restore)
                        protect_output(target,inputs);os.replace(restore,target)
                except (OSError,ValueError) as rollback_error:
                    failed.append(type(rollback_error).__name__)
            if failed:
                keep_recovery=True
                raise OSError('导出失败，原文件备份保存在：'+str(staging)) from error
            raise
    finally:
        if not keep_recovery:shutil.rmtree(staging)


def write_text_subtitle(path, body, inputs, overwrite=False, encoding='utf-8-sig'):
    path = protect_output(path, inputs)
    if path.suffix.casefold() not in ('.srt', '.lrc'):
        raise ValueError('输出文件必须为 .srt 或 .lrc。')
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not overwrite:
        raise FileExistsError('目标文件已存在，请更换文件名或确认覆盖。')
    atomic_text(path, body, inputs, encoding=encoding)


def write_ass(path, body, inputs, overwrite=False):
    path = protect_output(path, inputs)
    if path.suffix.casefold() != ".ass":
        raise ValueError("输出文件必须为 .ass。")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not overwrite:
        raise FileExistsError('目标文件已存在，请更换文件名或确认覆盖。')
    atomic_text(path, body, inputs, encoding="utf-8-sig")


def convert_ktv(source, target, no_overlap=False, overwrite=False):
    from .subtitles import parse_ass, recover_lyrics
    doc = parse_ass(source)
    lyrics = recover_lyrics(doc)
    entries = [(u.start, u.end, u.text) for u in lyrics]
    if no_overlap:
        # Deliberate opt-in; never applied to visual timing in the main flow.
        entries = [(a, min(b, entries[i+1][0]) if i+1 < len(entries) else b, t)
                   for i, (a, b, t) in enumerate(entries)]
        if any(not valid_time(a, b) for a, b, _ in entries):
            raise ValueError('存在同一时刻开始的多行歌词，无法自动转为单句无重叠模式，请先手动错开时间。')
    resolution = (int(doc.info.get("playresx", 1920)), int(doc.info.get("playresy", 1080)))
    write_ass(target, render_ass(entries, resolution), (source,), overwrite)
    return lyrics, doc.warnings
