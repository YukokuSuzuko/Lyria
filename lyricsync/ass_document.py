"""Parse, edit and serialize ASS documents without interpreting subtitle text."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any

from .ass_styles import (
    ASS_STYLE_FIELDS, AssStyle, _check_extras, _check_format, _extra_value, _finite, _integer, _resolution,
)


ASS_EVENT_FIELDS: tuple[str, ...] = (
    "Layer", "Start", "End", "Style", "Name", "MarginL", "MarginR", "MarginV", "Effect", "Text",
)

_INFO = "script info"
_GARBAGE = "aegisub project garbage"
_STYLES = "v4+ styles"
_EVENTS = "events"
_DEFAULT_FORMAT = {_STYLES: ASS_STYLE_FIELDS, _EVENTS: ASS_EVENT_FIELDS}
_STAMP = r"[0-9]+:[0-5][0-9]:[0-5][0-9][.,][0-9]{1,3}"
_EVENT_ATTRS = {
    "layer": "layer", "start": "start", "end": "end", "style": "style", "name": "name",
    "marginl": "margin_l", "marginr": "margin_r", "marginv": "margin_v",
    "effect": "effect", "text": "text",
}


def parse_ass_time(stamp: str) -> float:
    token = stamp.strip(" \t") if isinstance(stamp, str) else ""
    if not re.fullmatch(_STAMP, token):
        raise ValueError(f"无效的 ASS 时间戳：{stamp!r}")
    hours, minutes, seconds, fraction = re.split(r"[:,.]", token)
    try:
        milliseconds = ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000
        return (milliseconds + int(fraction.ljust(3, "0"))) / 1000
    except (ValueError, OverflowError) as exc:
        raise ValueError("ASS 时间超出范围") from exc


def format_ass_time(seconds: float) -> str:
    _finite(seconds, "时间")
    if seconds < 0:
        raise ValueError("ASS 时间不能为负数")
    if isinstance(seconds, int):
        ticks = seconds * 100
    else:
        ticks = int(Decimal(str(seconds)).scaleb(2).to_integral_value(rounding=ROUND_HALF_UP))
    hours, ticks = divmod(ticks, 360000)
    minutes, ticks = divmod(ticks, 6000)
    whole, fraction = divmod(ticks, 100)
    return f"{hours}:{minutes:02d}:{whole:02d}.{fraction:02d}"


def _timestamp(seconds: float, raw: str | None) -> str:
    if raw is not None:
        try:
            if parse_ass_time(raw) == seconds:
                return raw
        except ValueError:
            pass
    return format_ass_time(seconds)


@dataclass
class AssEvent:
    kind: str = "Dialogue"
    layer: int = 0
    start: float = 0.0
    end: float = 0.0
    start_raw: str | None = None
    end_raw: str | None = None
    style: str = "Default"
    name: str = ""
    margin_l: int = 0
    margin_r: int = 0
    margin_v: int = 0
    effect: str = ""
    text: str = ""
    extra_fields: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> AssEvent:
        if self.kind not in ("Dialogue", "Comment"):
            raise ValueError("事件必须是 Dialogue 或 Comment")
        _finite(self.start, "Start")
        _finite(self.end, "End")
        if not 0 <= self.start <= self.end:
            raise ValueError("事件时间必须满足 0 <= Start <= End")
        if type(self.layer) is not int:
            raise ValueError("Layer 必须是整数")
        for margin in (self.margin_l, self.margin_r, self.margin_v):
            if type(margin) is not int or margin < 0:
                raise ValueError("事件边距必须是非负整数")
        for attr in ("style", "name", "effect", "text"):
            value = getattr(self, attr)
            if (not isinstance(value, str) or "\n" in value or "\r" in value
                    or (attr != "text" and "," in value)):
                raise ValueError(f"{attr} 不是合法的单行 ASS 字段")
        _check_extras(self.extra_fields)
        return self

    def _field_value(self, column: str) -> Any:
        attr = _EVENT_ATTRS.get(column.casefold())
        if attr in ("start", "end"):
            return getattr(self, attr), getattr(self, attr + "_raw")
        return getattr(self, attr) if attr is not None else _extra_value(self.extra_fields, column)

    def _field_text(self, column: str) -> str:
        value = self._field_value(column)
        if column.casefold() in ("start", "end"):
            return _timestamp(*value)
        return str(value)


def _model_columns(columns: tuple[str, ...], is_event: bool) -> tuple[str, ...]:
    # Actor is an older spelling for Name. When both occur, preserve Actor as an extension.
    if is_event and not any(c.casefold() == "name" for c in columns):
        return tuple("Name" if c.casefold() == "actor" else c for c in columns)
    return columns


@lru_cache(maxsize=64)
def _event_pattern(keys: tuple[str, ...]) -> re.Pattern[str]:
    fields = []
    for key in keys:
        if key in ("start", "end"):
            fields.append(r"([ \t]*" + _STAMP + r"[ \t]*)")
        elif key == "text":
            fields.append("(.*)")
        else:
            fields.append("([^,]*)")
    return re.compile(",".join(fields))


def _event_cells(body: str, columns: tuple[str, ...]) -> list[str]:
    keys = tuple(column.casefold() for column in columns)
    if keys[-1] == "text":
        cells = body.split(",", len(keys) - 1)
        if len(cells) == len(keys) and all(
            re.fullmatch(_STAMP, cell.strip(" \t"))
            for key, cell in zip(keys, cells) if key in ("start", "end")
        ):
            return cells
    # A comma can be the fraction mark in a time, or subtitle text even before a suffix column.
    match = _event_pattern(keys).fullmatch(body)
    if match is None:
        raise ValueError("事件列数或时间戳与当前 Format 不符")
    return list(match.groups())


def _parse_event(kind: str, columns: tuple[str, ...], cells: list[str]) -> AssEvent:
    values = {}
    extras = {}
    for column, raw in zip(columns, cells):
        attr = _EVENT_ATTRS.get(column.casefold())
        if attr is None:
            extras[column] = raw
        elif attr in ("start", "end"):
            token = raw.strip(" \t")
            values[attr + "_raw"] = token
            values[attr] = parse_ass_time(token)
        elif attr in ("layer", "margin_l", "margin_r", "margin_v"):
            values[attr] = _integer(raw.strip(" \t") or "0", attr)
        elif attr == "text":
            values[attr] = raw
        else:
            values[attr] = raw.strip(" \t")
    # A Format may expose Start alone. A zero-duration interval represents its missing end.
    if "start" in values and "end" not in values:
        values["end"] = values["start"]
    return AssEvent(kind=kind, **values, extra_fields=extras)


@dataclass(eq=False)
class _Record:
    item: AssStyle | AssEvent
    columns: tuple[str, ...]
    prefix: str
    # Capture values separately from their mutable model so only changed cells are reformatted.
    cells: dict[str, tuple[Any, str]]


class _SourceLine(str):
    """A public section line is a string; parsed lines also carry their original terminator."""
    ending: str
    record: _Record | None

    def __new__(cls, text: str, ending: str = "") -> _SourceLine:
        line = super().__new__(cls, text)
        line.ending = ending
        line.record = None
        return line


@dataclass
class AssSection:
    name: str
    lines: list[str] = field(default_factory=list)
    _header: _SourceLine | None = field(default=None, init=False, repr=False, compare=False)


@dataclass
class AssDocument:
    sections: list[AssSection] = field(default_factory=list)
    script_info: dict[str, str] = field(default_factory=dict)
    garbage: dict[str, str] = field(default_factory=dict)
    style_format: tuple[str, ...] = ASS_STYLE_FIELDS
    styles: list[AssStyle] = field(default_factory=list)
    event_format: tuple[str, ...] = ASS_EVENT_FIELDS
    events: list[AssEvent] = field(default_factory=list)
    has_bom: bool = False
    newline: str = "\n"
    _read_formats: dict[str, tuple[str, ...]] = field(default_factory=dict, init=False, repr=False, compare=False)
    _final_newline: bool = field(default=True, init=False, repr=False, compare=False)

    def get_style(self, name: str) -> AssStyle | None:
        return next((style for style in self.styles if style.name == name), None)

    def set_style(self, style: AssStyle) -> None:
        style.validate()
        for index, current in enumerate(self.styles):
            if current.name == style.name:
                self.styles[index] = style
                return
        self.styles.append(style)


def _parts(line: str) -> tuple[str, str, str]:
    label, colon, body = line.partition(":")
    if not colon:
        return "", "", line
    # Only one separator space belongs to the prefix. Text can itself begin with spaces.
    gap = body[:1] if body.startswith((" ", "\t")) else ""
    return label.strip(), label + colon + gap, body[len(gap):]


def _metadata(line: str) -> tuple[str, str, str]:
    if line.lstrip(" \t").startswith((";", "!:")):
        return "", "", line
    return _parts(line)


def _format_fields(body: str) -> tuple[str, ...]:
    columns = tuple(name.strip() for name in body.split(","))
    _check_format(columns)
    return columns


def parse_ass_text(text: str) -> AssDocument:
    doc = AssDocument(has_bom=text.startswith("\ufeff"))
    body = text.removeprefix("\ufeff")
    first_break = re.search(r"\r\n|[\r\n]", body)
    if first_break:
        doc.newline = first_break[0]
    doc._final_newline = body.endswith(("\r", "\n"))
    section = None
    group = ""
    columns = ()
    for number, match in enumerate(re.finditer(r"([^\r\n]*)(\r\n|[\r\n]|$)", body), 1):
        if not match[0]:
            break
        line = _SourceLine(match[1], match[2])
        header = re.fullmatch(r"[ \t]*\[([^\]\r\n]+)\][ \t]*", line)
        if header:
            section = AssSection(header[1].strip())
            section._header = line
            doc.sections.append(section)
            group = section.name.casefold()
            columns = _DEFAULT_FORMAT.get(group, ())
            if group == _STYLES:
                doc.style_format = columns
            elif group == _EVENTS:
                doc.event_format = columns
            continue
        if section is None:
            section = AssSection("")  # Preamble before the first section.
            doc.sections.append(section)
        section.lines.append(line)
        try:
            if group in (_INFO, _GARBAGE):
                key, _, value = _metadata(line)
                if key:
                    mapping = doc.script_info if group == _INFO else doc.garbage
                    mapping[key] = value.strip(" \t")
            elif group in _DEFAULT_FORMAT:
                label, prefix, payload = _parts(line)
                tag = label.casefold()
                if tag == "format":
                    columns = _format_fields(payload)
                    if group == _STYLES:
                        doc.style_format = columns
                    else:
                        doc.event_format = columns
                    continue
                if group == _STYLES and tag == "style":
                    cells = payload.split(",")
                    item = AssStyle._from_cells(columns, cells)
                    doc.styles.append(item)
                elif group == _EVENTS and tag in ("dialogue", "comment"):
                    cells = _event_cells(payload, columns)
                    item = _parse_event(tag.title(), _model_columns(columns, True), cells)
                    doc.events.append(item)
                else:
                    continue
                keys = _model_columns(columns, group == _EVENTS)
                original = {key.casefold(): (item._field_value(key), raw) for key, raw in zip(keys, cells)}
                line.record = _Record(item, columns, prefix, original)
        except ValueError as exc:
            raise ValueError(f"第 {number} 行 [{section.name}]：{exc}") from exc
    doc._read_formats = {_STYLES: doc.style_format, _EVENTS: doc.event_format}
    return doc


type _Item = AssStyle | AssEvent
type _Placement = tuple[_Item, _Record | None]
type _OutputLine = tuple[str, str | None]


def _place_records(
    records: list[_Record], items: Sequence[_Item],
) -> tuple[dict[_Record, list[_Placement]], list[_Placement]]:
    """Keep surviving rows at their original comments and Format declarations."""
    slots: dict[_Record, list[_Placement]] = {record: [] for record in records}
    tail: list[_Placement] = []
    origins = {id(record.item): record for record in records}
    matcher = SequenceMatcher(None, [id(r.item) for r in records], [id(i) for i in items], autojunk=False)
    for _, a, b, c, d in matcher.get_opcodes():
        count = min(b - a, d - c)
        for record, item in zip(records[a:a + count], items[c:c + count]):
            slots[record].append((item, origins.get(id(item), record)))
        destination = slots[records[b]] if b < len(records) else tail
        destination.extend((item, origins.get(id(item))) for item in items[c + count:d])
    return slots, tail


def _record_text(item: _Item, columns: tuple[str, ...], original: _Record | None) -> str:
    kind = item.kind if isinstance(item, AssEvent) else "Style"
    prefix = kind + ": "
    if original:
        label, colon, space = original.prefix.partition(":")
        if label.strip().casefold() != kind.casefold():
            label = label.replace(label.strip(), kind, 1)
        prefix = label + colon + space
    keys = _model_columns(columns, isinstance(item, AssEvent))
    cells = []
    for key in keys:
        saved = original.cells.get(key.casefold()) if original else None
        if saved is not None and saved[0] == item._field_value(key):
            cells.append(saved[1])
        else:
            cells.append(item._field_text(key))
    if isinstance(item, AssEvent):
        indices = {key.casefold(): i for i, key in enumerate(keys)}
        if "start" in indices and "end" in indices:
            start, end = indices["start"], indices["end"]
            # One rounded edit can cross an untouched millisecond boundary. In that
            # case encode both ends at centiseconds to keep the interval readable.
            if parse_ass_time(cells[start]) > parse_ass_time(cells[end]):
                cells[start], cells[end] = format_ass_time(item.start), format_ass_time(item.end)
    return prefix + ",".join(cells)


_DEFAULT_STYLE = AssStyle()
_DEFAULT_EVENT = AssEvent()


def _extend_format(columns: tuple[str, ...], additions: Iterable[str], is_event: bool) -> tuple[str, ...]:
    seen = {c.casefold() for c in columns}
    extra = []
    for name in additions:
        if name.casefold() not in seen:
            extra.append(name)
            seen.add(name.casefold())
    if not extra:
        return columns
    if is_event and columns[-1].casefold() == "text":
        return (*columns[:-1], *extra, columns[-1])
    if is_event and "Text" in extra:
        extra.remove("Text")
        extra.append("Text")
    return (*columns, *extra)


def _columns_for_item(item: _Item, columns: tuple[str, ...]) -> tuple[str, ...]:
    """Extend a parsed projection only for data the edited row would otherwise lose."""
    is_event = isinstance(item, AssEvent)
    present = {c.casefold() for c in _model_columns(columns, is_event)}
    standard = ASS_EVENT_FIELDS if is_event else ASS_STYLE_FIELDS
    defaults = _DEFAULT_EVENT if is_event else _DEFAULT_STYLE
    additions = []
    for name in standard:
        if name.casefold() in present:
            continue
        expected = defaults._field_value(name)
        if is_event and name == "End":
            expected = (item.start, None)  # Same inference as _parse_event for a missing End.
        if item._field_value(name) != expected:
            additions.append(name)
    return _extend_format(columns, (*additions, *item.extra_fields), is_event)


def _before_trailing_blanks(lines: list[str]) -> int:
    end = len(lines)
    while end and not lines[end - 1].strip(" \t"):
        end -= 1
    return end


def _output(line: str, original: str | None = None) -> _OutputLine:
    return line, getattr(original, "ending", None)


def _table_lines(
    section: AssSection, group: str, slots: dict[_Record, list[_Placement]],
    tail: list[_Placement], override: tuple[str, ...] | None,
) -> list[_OutputLine]:
    output: list[_OutputLine] = []
    declared = active = _DEFAULT_FORMAT[group]
    unused_format = None
    has_format = any(_parts(line)[0].casefold() == "format" for line in section.lines)
    if not has_format and (section._header is None or override is not None):
        declared = active = override or active
        unused_format = len(output)
        output.append(_output("Format: " + ", ".join(active)))

    def append_rows(placements: list[_Placement], slot: str | None = None) -> None:
        nonlocal active, unused_format
        for index, (item, original) in enumerate(placements):
            item.validate()
            columns = override or _columns_for_item(item, original.columns if original else declared)
            if columns != active:
                if unused_format is None:
                    output.append(_output("Format: " + ", ".join(columns)))
                else:
                    # This declaration has served no row yet. Edit it in place, keeping its comments.
                    line, ending = output[unused_format]
                    _, prefix, _ = _parts(line)
                    output[unused_format] = (prefix + ", ".join(columns), ending)
                active = columns
            source_line = slot if index == len(placements) - 1 else None
            output.append(_output(_record_text(item, columns, original), source_line))
            unused_format = None

    end = _before_trailing_blanks(section.lines)
    for line in section.lines[:end]:
        label, prefix, body = _parts(line)
        if label.casefold() == "format":
            specified = _format_fields(body)
            declared = active = override or specified
            value = line if active == specified else prefix + ", ".join(active)
            unused_format = len(output)
            output.append(_output(value, line))
        elif (record := getattr(line, "record", None)) is not None:
            append_rows(slots[record], line)
        elif label.casefold() not in (("style",) if group == _STYLES else ("dialogue", "comment")):
            output.append(_output(line, line))
    append_rows(tail)
    output.extend(_output(line, line) for line in section.lines[end:])
    return output


def _metadata_lines(
    section: AssSection, index: int, mapping: dict[str, str], last: dict[str, tuple[int, int]],
    append_keys: bool,
) -> Iterator[_OutputLine]:
    end = _before_trailing_blanks(section.lines)
    for number, line in enumerate(section.lines[:end]):
        key, prefix, body = _metadata(line)
        if key and key not in mapping:
            continue
        rendered = line
        if key and last[key] == (index, number) and mapping[key] != body.strip(" \t"):
            left = body[:len(body) - len(body.lstrip(" \t"))]
            right = body[len(body.rstrip(" \t")):] if body.strip(" \t") else ""
            rendered = prefix + left + mapping[key] + right
        yield _output(rendered, line)
    if append_keys:
        for key, value in mapping.items():
            if key not in last:
                yield _output(f"{key}: {value}")
    for line in section.lines[end:]:
        yield _output(line, line)


def _sections_for_output(doc: AssDocument) -> list[AssSection]:
    sections = list(doc.sections)
    standard = ("Script Info", "Aegisub Project Garbage", "V4+ Styles", "Events")
    ranks = {name.casefold(): i for i, name in enumerate(standard)}
    groups = [s.name.casefold() for s in sections]
    for rank, (name, content) in enumerate(zip(standard, (doc.script_info, doc.garbage, doc.styles, doc.events))):
        group = name.casefold()
        if content and group not in groups:
            index = next((i for i, g in enumerate(groups) if ranks.get(g, -1) > rank), len(groups))
            sections.insert(index, AssSection(name))
            groups.insert(index, group)
    return sections


def _document_lines(doc: AssDocument) -> Iterator[_OutputLine]:
    sections = _sections_for_output(doc)
    last_section = {}
    last_key: dict[str, dict[str, tuple[int, int]]] = {_INFO: {}, _GARBAGE: {}}
    records: dict[str, list[_Record]] = {_STYLES: [], _EVENTS: []}
    for index, section in enumerate(sections):
        group = section.name.casefold()
        last_section[group] = index
        for number, line in enumerate(section.lines):
            if group in last_key:
                key, _, _ = _metadata(line)
                if key:
                    last_key[group][key] = index, number
            elif group in records and (record := getattr(line, "record", None)) is not None:
                records[group].append(record)

    formats = {_STYLES: doc.style_format, _EVENTS: doc.event_format}
    placements = {
        _STYLES: _place_records(records[_STYLES], doc.styles),
        _EVENTS: _place_records(records[_EVENTS], doc.events),
    }
    for columns in formats.values():
        _check_format(columns)
    for mapping in (doc.script_info, doc.garbage):
        for key, value in mapping.items():
            if (not isinstance(key, str) or not key.strip() or key != key.strip()
                    or key.startswith(";") or key == "!" or any(c in key for c in ":\r\n")
                    or not isinstance(value, str) or "\n" in value or "\r" in value):
                raise ValueError("脚本信息和工程信息必须使用单行键值")
    for index, section in enumerate(sections):
        group = section.name.casefold()
        if section.name:
            header = section._header
            if header is not None and header.strip()[1:-1].strip() == section.name:
                yield _output(header, header)
            else:
                yield _output(f"[{section.name}]", header)
        is_last = index == last_section[group]
        if group in formats:
            slots, tail = placements[group]
            read_format = doc._read_formats.get(group, _DEFAULT_FORMAT[group])
            override = formats[group] if formats[group] != read_format else None
            yield from _table_lines(section, group, slots, tail if is_last else [], override)
        elif group in last_key:
            mapping = doc.script_info if group == _INFO else doc.garbage
            yield from _metadata_lines(section, index, mapping, last_key[group], is_last)
        else:
            for line in section.lines:
                yield _output(line, line)


def serialize_ass(doc: AssDocument, *, preserve_raw: bool = False) -> str:
    """Emit LF-terminated ASS, or restore original BOM, line endings and end-of-file."""
    lines = list(_document_lines(doc))
    if not preserve_raw:
        return "\n".join(line for line, _ in lines) + "\n"
    if doc.newline not in ("\n", "\r\n", "\r"):
        raise ValueError("无效的换行符")
    result = ["\ufeff"] if doc.has_bom else []
    for index, (line, ending) in enumerate(lines):
        result.append(line)
        if index < len(lines) - 1 or doc._final_newline:
            result.append(ending or doc.newline)
    return "".join(result)


def build_ass_document(
    styles: Sequence[AssStyle], events: Sequence[AssEvent], *,
    resolution: tuple[int, int] = (1920, 1080), title: str = "Lyria subtitles",
    wrap_style: int = 0, scaled_border_and_shadow: bool = True,
    script_info_extra: dict[str, str] | None = None,
) -> AssDocument:
    width, height = _resolution(resolution)
    if type(wrap_style) is not int or not 0 <= wrap_style <= 3:
        raise ValueError("WrapStyle 必须是 0 到 3 的整数")
    if type(scaled_border_and_shadow) is not bool:
        raise ValueError("ScaledBorderAndShadow 必须是布尔值")
    info = {
        "Title": title, "ScriptType": "v4.00+", "PlayResX": str(width), "PlayResY": str(height),
        "WrapStyle": str(wrap_style), "ScaledBorderAndShadow": "yes" if scaled_border_and_shadow else "no",
    }
    if script_info_extra:
        info.update(script_info_extra)
    style_rows = [s.validate() for s in styles]
    event_rows = [e.validate() for e in events]
    return AssDocument(
        sections=[AssSection("Script Info", [""]), AssSection("V4+ Styles", [""]), AssSection("Events")],
        script_info=info, styles=style_rows, events=event_rows,
        style_format=_extend_format(ASS_STYLE_FIELDS, (k for s in style_rows for k in s.extra_fields), False),
        event_format=_extend_format(ASS_EVENT_FIELDS, (k for e in event_rows for k in e.extra_fields), True),
    )


def build_ass_text(styles: Sequence[AssStyle], events: Sequence[AssEvent], **kwargs: Any) -> str:
    return serialize_ass(build_ass_document(styles, events, **kwargs))
