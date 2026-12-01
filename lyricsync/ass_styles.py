"""ASS V4+ style fields, colours and legacy Lyria style conversion."""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import asdict, dataclass, field, fields
from typing import Any


ASS_STYLE_FIELDS: tuple[str, ...] = (
    "Name", "Fontname", "Fontsize",
    "PrimaryColour", "SecondaryColour", "OutlineColour", "BackColour",
    "Bold", "Italic", "Underline", "StrikeOut",
    "ScaleX", "ScaleY", "Spacing", "Angle",
    "BorderStyle", "Outline", "Shadow",
    "Alignment", "MarginL", "MarginR", "MarginV", "Encoding",
)

_COLOURS = ("primary_colour", "secondary_colour", "outline_colour", "back_colour")
_FLAGS = ("bold", "italic", "underline", "strikeout")
_NUMBERS = ("fontsize", "scale_x", "scale_y", "spacing", "angle", "outline", "shadow")
_INTEGERS = ("border_style", "alignment", "margin_l", "margin_r", "margin_v", "encoding")


def ass_color_to_rgba(value: str) -> tuple[str, int]:
    """Return RGB and ASS transparency (zero is opaque)."""
    token = value.strip() if isinstance(value, str) else ""
    match = re.fullmatch(r"&[Hh]([0-9A-Fa-f]{8}|[0-9A-Fa-f]{6})&?", token)
    if match:
        number = int(match[1], 16)
    elif re.fullmatch(r"[+-]?[0-9]+", token):
        try:
            number = int(token)
        except ValueError as exc:
            raise ValueError("ASS 十进制颜色过长") from exc
        if not -(1 << 31) <= number < (1 << 32):
            raise ValueError("ASS 十进制颜色超出 32 位范围")
        number &= 0xFFFFFFFF
    else:
        raise ValueError(f"无效的 ASS 颜色：{value!r}")
    return f"#{number & 255:02X}{(number >> 8) & 255:02X}{(number >> 16) & 255:02X}", number >> 24


def rgba_to_ass_color(rgb_hex: str, alpha: int = 0) -> str:
    if not isinstance(rgb_hex, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", rgb_hex):
        raise ValueError("RGB 颜色必须是 #RRGGBB 格式")
    if type(alpha) is not int or not 0 <= alpha <= 255:
        raise ValueError("ASS 透明度必须是 0 到 255 的整数")
    red, green, blue = rgb_hex[1:3], rgb_hex[3:5], rgb_hex[5:7]
    return f"&H{alpha:02X}{blue.upper()}{green.upper()}{red.upper()}"


def normalize_ass_color(value: str) -> str:
    return rgba_to_ass_color(*ass_color_to_rgba(value))


def _check_format(columns: tuple[str, ...]) -> None:
    if not columns or isinstance(columns, str):
        raise ValueError("Format 必须包含至少一列")
    seen = set()
    for name in columns:
        if (not isinstance(name, str) or not name.strip() or name != name.strip()
                or any(c in name for c in ",\r\n")):
            raise ValueError(f"无效的 Format 列名：{name!r}")
        if name.casefold() in seen:
            raise ValueError(f"重复的 Format 列名：{name}")
        seen.add(name.casefold())


def _check_extras(extras: dict[str, str]) -> None:
    if not isinstance(extras, dict):
        raise ValueError("extra_fields 必须是列名到字符串的字典")
    if extras:
        _check_format(tuple(extras))
    for name, value in extras.items():
        if not isinstance(value, str) or any(c in value for c in ",\r\n"):
            raise ValueError(f"{name} 扩展字段必须是无逗号的单行字符串")


def _extra_value(extras: dict[str, str], column: str) -> str:
    if column in extras:
        return extras[column]
    folded = column.casefold()
    return next((value for key, value in extras.items() if key.casefold() == folded), "")


def _finite(value: float, name: str) -> None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            if math.isfinite(value):
                return
        except OverflowError:
            pass
    raise ValueError(f"{name} 必须是有限数字")


def _resolution(value: tuple[int, int]) -> tuple[int, int]:
    if (not isinstance(value, (list, tuple)) or len(value) != 2
            or any(type(n) is not int or n <= 0 for n in value)):
        raise ValueError("分辨率必须是两个正整数")
    return value[0], value[1]


def _integer(token: str, name: str) -> int:
    if not re.fullmatch(r"[+-]?[0-9]+", token):
        raise ValueError(f"{name} 必须是整数：{token!r}")
    return int(token)


def _style_value(attr: str, raw: str) -> Any:
    token = raw.strip(" \t")
    if attr in _FLAGS:
        value = token.casefold()
        if value in ("-1", "1", "true", "yes"):
            return True
        if value in ("0", "false", "no"):
            return False
        raise ValueError(f"{attr} 的布尔值无效：{token!r}")
    if attr in _NUMBERS:
        return float(token)
    if attr in _INTEGERS:
        return _integer(token, attr)
    return token


@dataclass
class AssStyle:
    name: str = "Default"
    fontname: str = "Microsoft YaHei"
    fontsize: float = 48.0
    primary_colour: str = "&H00FFFFFF"
    secondary_colour: str = "&H000000FF"
    outline_colour: str = "&H00101010"
    back_colour: str = "&H80000000"
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strikeout: bool = False
    scale_x: float = 100.0
    scale_y: float = 100.0
    spacing: float = 0.0
    angle: float = 0.0
    border_style: int = 1
    outline: float = 2.0
    shadow: float = 1.0
    alignment: int = 2
    margin_l: int = 60
    margin_r: int = 60
    margin_v: int = 55
    encoding: int = 1
    extra_fields: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> AssStyle:
        for attr in ("name", "fontname"):
            value = getattr(self, attr)
            if (not isinstance(value, str) or not value.strip() or len(value) > 80
                    or "," in value or any(unicodedata.category(c) == "Cc" for c in value)):
                raise ValueError(f"{attr} 必须为 1 到 80 个字符，且不含逗号或控制字符")
        for attr in _COLOURS:
            setattr(self, attr, normalize_ass_color(getattr(self, attr)))
        for attr in _FLAGS:
            if type(getattr(self, attr)) is not bool:
                raise ValueError(f"{attr} 必须是布尔值")
        for attr in _NUMBERS:
            _finite(getattr(self, attr), attr)
        if not 1 <= self.fontsize <= 512:
            raise ValueError("fontsize 必须在 1 到 512 之间")
        if self.scale_x <= 0 or self.scale_y <= 0:
            raise ValueError("ScaleX 和 ScaleY 必须为正数")
        if self.outline < 0 or self.shadow < 0:
            raise ValueError("Outline 和 Shadow 不能为负数")
        for attr in _INTEGERS:
            value = getattr(self, attr)
            if type(value) is not int or value < 0:
                raise ValueError(f"{attr} 必须是非负整数")
        if self.border_style not in (1, 3):
            raise ValueError("BorderStyle 必须为 1 或 3")
        if not 1 <= self.alignment <= 9:
            raise ValueError("Alignment 必须在 1 到 9 之间")
        _check_extras(self.extra_fields)
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self.validate())

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AssStyle:
        values = dict(data)
        if isinstance(values.get("extra_fields"), dict):
            values["extra_fields"] = values["extra_fields"].copy()
        return cls(**values)

    @classmethod
    def _from_cells(cls, columns: tuple[str, ...], cells: list[str]) -> AssStyle:
        if len(cells) != len(columns):
            raise ValueError(f"Style 需要 {len(columns)} 列，实际为 {len(cells)} 列")
        values = {}
        extras = {}
        for name, raw in zip(columns, cells):
            attr = _STYLE_ATTRS.get(name.casefold())
            if attr is None:
                extras[name] = raw
            else:
                values[attr] = _style_value(attr, raw)
        return cls(**values, extra_fields=extras)

    @classmethod
    def from_ass_line(cls, line: str, format_fields: tuple[str, ...] = ASS_STYLE_FIELDS) -> AssStyle:
        _check_format(format_fields)
        header, colon, body = line.partition(":")
        if not colon or header.strip().casefold() != "style" or "\r" in line or "\n" in line:
            raise ValueError("需要一行 Style: 样式记录")
        if body.startswith((" ", "\t")):
            body = body[1:]
        return cls._from_cells(format_fields, body.split(","))

    def _field_value(self, column: str) -> Any:
        attr = _STYLE_ATTRS.get(column.casefold())
        return getattr(self, attr) if attr is not None else _extra_value(self.extra_fields, column)

    def _field_text(self, column: str) -> str:
        attr = _STYLE_ATTRS.get(column.casefold())
        value = self._field_value(column)
        if attr in _FLAGS:
            return "-1" if value else "0"
        if attr in _NUMBERS:
            text = f"{value:.3f}".rstrip("0").rstrip(".")
            if text == "-0":
                return "0"
            # Scale must stay positive even at the smallest writable precision.
            if text == "0" and attr in ("scale_x", "scale_y"):
                return "0.001"
            return text
        return str(value)

    def to_ass_line(self, format_fields: tuple[str, ...] = ASS_STYLE_FIELDS) -> str:
        self.validate()
        _check_format(format_fields)
        return "Style: " + ",".join(self._field_text(column) for column in format_fields)

    @classmethod
    def from_legacy_style(
        cls, legacy: dict[str, Any], *, name: str = "Default",
        resolution: tuple[int, int] = (1920, 1080), alignment: int = 2,
        margin_l: int | None = None, margin_r: int | None = None, margin_v: int | None = None,
    ) -> AssStyle:
        width, height = _resolution(resolution)
        return cls(
            name=name, fontname=legacy["font"], fontsize=legacy["size"],
            primary_colour=rgba_to_ass_color(legacy["color"]),
            bold=legacy["bold"], italic=legacy["italic"], alignment=alignment,
            outline=max(1.0, float(round(height / 540))), shadow=1.0,
            margin_l=round(width * 0.06) if margin_l is None else margin_l,
            margin_r=round(width * 0.06) if margin_r is None else margin_r,
            margin_v=max(20, round(height * 0.055)) if margin_v is None else margin_v,
        )

    def to_legacy_style(self) -> dict[str, Any]:
        self.validate()
        return {
            "font": self.fontname, "size": max(8, min(512, int(round(self.fontsize)))),
            "color": ass_color_to_rgba(self.primary_colour)[0],
            "bold": self.bold, "italic": self.italic,
        }


_STYLE_ATTRS = {
    f.name.replace("_", ""): f.name for f in fields(AssStyle) if f.name != "extra_fields"
}
