"""Convert a limited SVG geometry subset to ASS vector drawing commands."""
from __future__ import annotations

import math
import re
from typing import Any
from xml.etree import ElementTree as ET

from .ass_styles import rgba_to_ass_color


def _preset(key: str, name: str, description: str, d: str, color: str, outline: str | None = None) -> dict[str, str]:
    preset = dict(id=key, name=name, description=description,
                  svg=f'<svg xmlns="http://www.w3.org/2000/svg"><path d="{d}"/></svg>', default_color=color)
    if outline is not None:
        preset["outline_color"] = outline
    return preset


BUILTIN_SVG_PRESETS: dict[str, dict[str, str]] = {
    row["id"]: row for row in (
        _preset("star", "四芒星光", "细长四芒星", "M50 0Q56 44 100 50Q56 56 50 100Q44 56 0 50Q44 44 50 0Z", "#FFE4A0"),
        _preset("gold_star", "暖金立体星", "适合歌词句尾的暖金五角星",
                "M50 4 L63 35 L97 38 L71 60 L79 93 L50 75 L21 93 L29 60 L3 38 L37 35 Z", "#FFD452", "#E67E00"),
        _preset("heart", "圆润爱心", "柔和曲线爱心", "M50 88C42 81 7 57 7 31C7 9 34 0 50 24C66 0 93 9 93 31C93 57 58 81 50 88Z", "#FF9AB8"),
        _preset("ribbon_plate", "斜切底板", "带斜角的字幕衬板", "M20 0H212Q220 0 216 8L198 48Q195 54 187 54H8Q0 54 4 46L20 0Z", "#55427D"),
        _preset("sparkle", "双星闪耀", "一大一小的双星", "M38 0L47 27L76 38L47 47L38 76L27 47L0 38L27 27Z M83 0L88 12L100 17L88 22L83 34L78 22L66 17L78 12Z", "#EACFFF"),
        _preset("music_note", "音符装饰", "带弧线的单音符", "M45 13L81 5V54L73 56V23L53 28V69C53 86 20 93 14 79C8 66 28 56 45 62Z", "#C2BDFF"),
        _preset("rounded_badge", "圆角角标", "四边圆润的底框", "M20 0H100Q120 0 120 20V42Q120 62 100 62H20Q0 62 0 42V20Q0 0 20 0Z", "#6E65B8"),
    )
}


def get_svg_presets() -> list[dict[str, str]]:
    return [row.copy() for row in BUILTIN_SVG_PRESETS.values()]


_NUM = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_LENGTH = re.compile(_NUM.pattern + r"(?:px)?\Z")
_COMMANDS = frozenset("MmLlHhVvCcSsQqTtAaZz")
_ARITY = dict(M=2, L=2, H=1, V=1, C=6, S=4, Q=4, T=2, A=7)
_TRANSFORM = re.compile(r"(translate|scale)\s*\(([^()]*)\)")
_UNSAFE_XML = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_SVG_NS = "{http://www.w3.org/2000/svg}"
_HIDDEN_CONTAINER = {"defs", "symbol", "clipPath", "mask", "pattern", "marker", "metadata", "title", "desc", "style", "script", "foreignObject"}
_Point = tuple[float, float]
_Command = tuple[str, tuple[float, ...]]
_Matrix = tuple[float, float, float, float]
_IDENTITY: _Matrix = (1.0, 1.0, 0.0, 0.0)


def _finite(value: object, field: str) -> float:
    if type(value) not in (float, int):
        raise ValueError(f"{field} 必须是有限数值")
    try:
        result = float(value)
    except OverflowError as exc:
        raise ValueError(f"{field} 必须是有限数值") from exc
    if not math.isfinite(result):
        raise ValueError(f"{field} 必须是有限数值")
    return result


class _Scan:
    def __init__(self, text: str) -> None:
        self.text = text
        self.i = 0

    def white(self) -> None:
        while self.i < len(self.text) and self.text[self.i] in " \r\n\t":
            self.i += 1

    def peek(self) -> str:
        self.white()
        return self.text[self.i:self.i + 1]

    def number(self, *, allow_comma: bool = True, flag: bool = False) -> float:
        self.white()
        if allow_comma and self.text[self.i:self.i + 1] == ",":
            self.i += 1
            self.white()
        if flag:
            char = self.text[self.i:self.i + 1]
            if char not in ("0", "1"):
                raise ValueError(f"SVG 弧线标志必须是 0 或 1（位置 {self.i}）")
            self.i += 1
            return float(char)
        match = _NUM.match(self.text, self.i)
        if match is None:
            raise ValueError(f"SVG 缺少有效数值（位置 {self.i}）")
        self.i = match.end()
        return _finite(float(match.group()), "SVG 坐标")


def _reflect(point: _Point, control: _Point | None) -> _Point:
    return point if control is None else (2 * point[0] - control[0], 2 * point[1] - control[1])


def _quadratic(start: _Point, control: _Point, end: _Point) -> _Command:
    return ("b", (
        (start[0] + 2 * control[0]) / 3, (start[1] + 2 * control[1]) / 3,
        (end[0] + 2 * control[0]) / 3, (end[1] + 2 * control[1]) / 3,
        *end,
    ))


def _arc(start: _Point, end: _Point, rx: float, ry: float, rotation: float, large: bool, sweep: bool) -> list[_Command]:
    if start == end:
        return []
    rx, ry = abs(rx), abs(ry)
    if not rx or not ry:
        return [("l", end)]
    rad = math.radians(rotation % 360)
    c, s = math.cos(rad), math.sin(rad)
    dx, dy = (start[0] - end[0]) / 2, (start[1] - end[1]) / 2
    u, v = c * dx + s * dy, -s * dx + c * dy
    ratio = math.hypot(u / rx, v / ry)
    if not math.isfinite(ratio) or ratio == 0:
        raise ValueError("SVG 弧线数值超出可计算范围")
    if ratio > 1:
        rx, ry = rx * ratio, ry * ratio
        ratio = 1.0
    un, vn = u / rx, v / ry
    sign = -1 if large == sweep else 1
    # Unit-space quotient keeps the squared radii out of the formula.
    factor = sign * math.sqrt(max(0.0, 1 - ratio * ratio))
    cu, cv = factor * (vn / ratio), -factor * (un / ratio)
    cx = c * (rx * cu) - s * (ry * cv) + (start[0] + end[0]) / 2
    cy = s * (rx * cu) + c * (ry * cv) + (start[1] + end[1]) / 2
    angle = math.atan2(vn - cv, un - cu)
    finish = math.atan2(-vn - cv, -un - cu)
    delta = (finish - angle) % math.tau if sweep else -((angle - finish) % math.tau)
    if delta == 0:
        if not large:
            return [("l", end)]
        delta = math.tau if sweep else -math.tau
    count = max(1, math.ceil(abs(delta) / (math.pi / 2)))
    step = delta / count

    def point_at(t: float) -> _Point:
        x, y = rx * math.cos(t), ry * math.sin(t)
        return cx + c * x - s * y, cy + s * x + c * y

    def tangent(t: float) -> _Point:
        x, y = -rx * math.sin(t), ry * math.cos(t)
        return c * x - s * y, s * x + c * y

    result: list[_Command] = []
    alpha = 4 / 3 * math.tan(step / 4)
    for j in range(count):
        a, b = angle + j * step, angle + (j + 1) * step
        p = start if j == 0 else point_at(a)
        q = end if j == count - 1 else point_at(b)
        d1, d2 = tangent(a), tangent(b)
        result.append(("b", (p[0] + alpha * d1[0], p[1] + alpha * d1[1],
                             q[0] - alpha * d2[0], q[1] - alpha * d2[1], *q)))
    return result


def _parse_path(d: str) -> list[_Command]:
    if not isinstance(d, str):
        raise ValueError("SVG 路径必须为字符串")
    scan = _Scan(d)
    out: list[_Command] = []
    cursor: _Point = (0.0, 0.0)
    start = cursor
    cubic = quadratic = None
    cmd = ""
    while char := scan.peek():
        explicit = char in _COMMANDS
        if explicit:
            cmd = char
            scan.i += 1
        if not cmd or (not out and cmd.upper() != "M"):
            raise ValueError(f"SVG 路径必须由移动命令开始（位置 {scan.i}）")
        kind = cmd.upper()
        relative = cmd.islower()
        if kind == "Z":
            if cursor != start:
                out.append(("l", start))
            cursor = start
            cubic = quadratic = None
            cmd = ""  # A closepath has no implicit numeric repetitions.
            continue
        values = [
            scan.number(allow_comma=not explicit or j > 0, flag=kind == "A" and j in (3, 4))
            for j in range(_ARITY[kind])
        ]

        def point(x: float, y: float) -> _Point:
            return (cursor[0] + x, cursor[1] + y) if relative else (x, y)

        if kind == "H":
            end = (cursor[0] + values[0] if relative else values[0], cursor[1])
        elif kind == "V":
            end = (cursor[0], cursor[1] + values[0] if relative else values[0])
        else:
            end = point(*values[-2:])
        next_cubic = next_quadratic = None
        if kind == "M":
            start = end
            cmd = "l" if relative else "L"
            out.append(("m", end))
        elif kind in ("L", "H", "V"):
            out.append(("l", end))
        elif kind in ("C", "S"):
            first = point(*values[:2]) if kind == "C" else _reflect(cursor, cubic)
            next_cubic = point(*values[-4:-2])
            out.append(("b", (*first, *next_cubic, *end)))
        elif kind in ("Q", "T"):
            next_quadratic = point(*values[:2]) if kind == "Q" else _reflect(cursor, quadratic)
            out.append(_quadratic(cursor, next_quadratic, end))
        else:
            out.extend(_arc(cursor, end, *values[:3], bool(values[3]), bool(values[4])))
        cursor, cubic, quadratic = end, next_cubic, next_quadratic
    if not any(kind != "m" for kind, _ in out):
        raise ValueError("SVG 路径不含可绘制线段")
    _check_commands(out)
    return out


def _check_commands(commands: list[_Command]) -> None:
    for _, values in commands:
        if not all(map(math.isfinite, values)):
            raise ValueError("SVG 坐标超出可计算范围")


def _format_number(value: float, precision: int) -> str:
    rounded = round(value, precision)
    return (f"{rounded:.{precision}f}".rstrip("0").rstrip(".") if precision else f"{rounded:.0f}") if rounded else "0"


def _apply(commands: list[_Command], matrix: _Matrix) -> list[_Command]:
    sx, sy, tx, ty = matrix
    out = [(kind, tuple(c * (sy if i % 2 else sx) + (ty if i % 2 else tx)
                        for i, c in enumerate(coords))) for kind, coords in commands]
    _check_commands(out)
    return out


def _drawing(commands: list[_Command], precision: int) -> str:
    return " ".join(f"{kind} {' '.join(_format_number(n, precision) for n in coords)}" for kind, coords in commands)


def svg_path_to_ass_drawing(
    d: str, *, scale: float = 1.0, translate_x: float = 0.0,
    translate_y: float = 0.0, precision: int = 1,
) -> str:
    """Return the ASS commands for SVG path data, using scale then translation."""
    s = _finite(scale, "缩放比例")
    if type(precision) is not int or not 0 <= precision <= 15:
        raise ValueError("坐标精度必须为 0 到 15 的整数")
    matrix = (s, s, _finite(translate_x, "横向偏移"), _finite(translate_y, "纵向偏移"))
    return _drawing(_apply(_parse_path(d), matrix), precision)


def _number_list(text: str) -> list[float]:
    scan = _Scan(text)
    result: list[float] = []
    while scan.peek():
        result.append(scan.number(allow_comma=bool(result)))
    return result


def _compose(outer: _Matrix, inner: _Matrix) -> _Matrix:
    ax, ay, a, b = outer
    bx, by, c, d = inner
    result = (ax * bx, ay * by, ax * c + a, ay * d + b)
    if not all(map(math.isfinite, result)):
        raise ValueError("SVG 变换超出可计算范围")
    return result


def _transform(text: str) -> _Matrix:
    scanner = _Scan(text)
    matrix = _IDENTITY
    previous = False
    while char := scanner.peek():
        if previous and char == ",":
            scanner.i += 1
            scanner.white()
        match = _TRANSFORM.match(text, scanner.i)
        if match is None:
            raise ValueError("SVG 仅支持 translate 和 scale 变换")
        scanner.i = match.end()
        vals = _number_list(match[2])
        if len(vals) not in (1, 2):
            raise ValueError(f"SVG {match[1]} 变换需要 1 或 2 个数值")
        x = vals[0]
        entry = ((1.0, 1.0, x, vals[1] if len(vals) == 2 else 0.0) if match[1] == "translate"
                 else (x, vals[1] if len(vals) == 2 else x, 0.0, 0.0))
        matrix = _compose(matrix, entry)
        previous = True
    return matrix


def _length(elem: ET.Element, name: str, default: float = 0.0) -> float:
    raw = elem.get(name)
    if raw is None:
        return default
    raw = raw.strip()
    if not _LENGTH.fullmatch(raw):
        raise ValueError(f"SVG 属性 {name} 仅支持数值或 px 单位")
    return _finite(float(raw.removesuffix("px")), f"SVG 属性 {name}")


def _shape(tag: str, node: ET.Element) -> list[_Command]:
    if tag == "path":
        d = node.get("d", "")
        return _parse_path(d) if d.strip() else []
    if tag in ("polygon", "polyline"):
        ns = _number_list(node.get("points", ""))
        if not ns:
            return []
        if len(ns) % 2:
            raise ValueError("SVG 多边形坐标必须成对")
        points = list(zip(ns[::2], ns[1::2]))
        if len(points) < 2:
            return []
        if tag == "polygon" and points[-1] != points[0]:
            points.append(points[0])
        return [("m", points[0])] + [("l", p) for p in points[1:]]
    if tag in ("ellipse", "circle"):
        x, y = _length(node, "cx"), _length(node, "cy")
        rx = _length(node, "r" if tag == "circle" else "rx")
        ry = rx if tag == "circle" else _length(node, "ry")
        if min(rx, ry) < 0:
            raise ValueError("SVG 半径不能为负")
        if not rx or not ry:
            return []
        return _parse_path(f"M{x+rx} {y} A{rx} {ry} 0 0 1 {x-rx} {y} A{rx} {ry} 0 0 1 {x+rx} {y}Z")
    x, y, w, h = (_length(node, field) for field in ("x", "y", "width", "height"))
    rx = _length(node, "rx")
    ry = _length(node, "ry", rx)
    if node.get("rx") is None:
        rx = ry
    if min(w, h, rx, ry) < 0:
        raise ValueError("SVG 矩形的尺寸和圆角半径不能为负")
    if not w or not h:
        return []
    rx, ry = min(rx, w / 2), min(ry, h / 2)
    if not rx or not ry:
        return _parse_path(f"M{x} {y}H{x+w}V{y+h}H{x}Z")
    return _parse_path(
        f"M{x+rx} {y}H{x+w-rx} A{rx} {ry} 0 0 1 {x+w} {y+ry}"
        f"V{y+h-ry} A{rx} {ry} 0 0 1 {x+w-rx} {y+h}"
        f"H{x+rx} A{rx} {ry} 0 0 1 {x} {y+h-ry}"
        f"V{y+ry} A{rx} {ry} 0 0 1 {x+rx} {y}Z"
    )


def _geometry(svg_text: str) -> tuple[list[_Command], int]:
    if not isinstance(svg_text, str):
        raise ValueError("SVG 输入必须为字符串")
    source = svg_text.strip().removeprefix("\ufeff").lstrip()
    if not source.startswith("<"):
        if raw := re.fullmatch(r"""d\s*=\s*(?:"([^"]*)"|'([^']*)')""", source, re.DOTALL):
            source = raw[1] if raw[1] is not None else raw[2]
        return _parse_path(source), 1
    if _UNSAFE_XML.search(source):
        raise ValueError("SVG 不允许 DTD 或实体声明")
    try:
        root = ET.fromstring(source)
    except ET.ParseError as exc:
        raise ValueError("SVG XML 格式无效") from exc
    if root.tag.removeprefix(_SVG_NS) != "svg":
        raise ValueError("SVG XML 缺少 svg 根节点")
    output: list[_Command] = []
    count = 0
    stack = [(root, _IDENTITY)]
    while stack:
        node, inherited = stack.pop()
        tag = node.tag.removeprefix(_SVG_NS)
        if tag.startswith("{") or tag in _HIDDEN_CONTAINER or node.get("display") == "none":
            continue
        if tag not in ("svg", "g", "path", "rect", "circle", "ellipse", "polygon", "polyline"):
            continue
        matrix = _compose(inherited, _transform(node.get("transform", "")))
        if tag in ("svg", "g"):
            stack.extend((child, matrix) for child in reversed(list(node)))
            continue
        commands = _shape(tag, node)
        if commands:
            output.extend(_apply(commands, matrix))
            count += 1
    if not count:
        raise ValueError("SVG 中没有可绘制的支持图形")
    return output, count


def _cubic_extrema(a: float, b: float, c: float, d: float) -> list[float]:
    # Shift/scale first so derivative coefficients cannot overflow when the
    # control points are finite, even for large offsets or opposite signs.
    divisor = max(abs(a), abs(b), abs(c), abs(d))
    if not divisor:
        return []
    p, q, r, s = (v / divisor for v in (a, b, c, d))
    v1, v2, v3 = q - p, r - q, s - r
    aa, bb, cc = v1 - 2 * v2 + v3, 2 * (v2 - v1), v1
    if abs(aa) <= 1e-15 * max(abs(bb), abs(cc)):
        roots = [-cc / bb] if bb else []
    else:
        discriminant = bb * bb - 4 * aa * cc
        if discriminant < 0:
            return []
        value = -0.5 * (bb + math.copysign(math.sqrt(discriminant), bb))
        roots = (value / aa, cc / value) if value else (0.0,)
    results = []
    for t in roots:
        if 0 < t < 1:
            u = 1 - t
            results.append((u**3 * p + 3 * t * u**2 * q + 3 * u * t**2 * r + t**3 * s) * divisor)
    return results


def _bounds(commands: list[_Command]) -> list[float]:
    bounds = [math.inf, math.inf, -math.inf, -math.inf]
    cursor = (0.0, 0.0)
    for kind, coords in commands:
        end = coords[-2:]
        if kind != "m":
            for i in (0, 1):
                values = [cursor[i], end[i]]
                if kind == "b":
                    values.extend(_cubic_extrema(cursor[i], coords[i], coords[2+i], end[i]))
                bounds[i] = min(bounds[i], *values)
                bounds[i+2] = max(bounds[i+2], *values)
        cursor = end
    return bounds


def _split_single_curve_contours(commands: list[_Command]) -> list[_Command]:
    """Split self-closing lone cubics that libass otherwise fails to fill."""
    result: list[_Command] = []
    start = 0
    while start < len(commands):
        stop = start + 1
        while stop < len(commands) and commands[stop][0] != "m":
            stop += 1
        if stop - start > 1:
            move, *segments = commands[start:stop]
            result.append(move)
            kind, coords = segments[0]
            if len(segments) == 1 and kind == "b" and move[1] == coords[-2:]:
                p, q, r, s = move[1], coords[:2], coords[2:4], coords[4:]

                def midpoint(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, ...]:
                    return tuple(x / 2 + y / 2 for x, y in zip(a, b))

                pq, qr, rs = midpoint(p, q), midpoint(q, r), midpoint(r, s)
                pqr, qrs = midpoint(pq, qr), midpoint(qr, rs)
                center = midpoint(pqr, qrs)
                result.extend((("b", (*pq, *pqr, *center)), ("b", (*qrs, *rs, *s))))
            else:
                result.extend(segments)
        start = stop
    return result


def _color(rgb: str) -> str:
    return "&H" + rgba_to_ass_color(rgb)[4:] + "&"


def _normalised_drawing(commands: list[_Command], min_x: float, min_y: float,
                        scale: float, *, precision: int) -> str:
    fitted = [(kind, tuple((value - (min_y if i % 2 else min_x)) * scale
                           for i, value in enumerate(coords))) for kind, coords in commands]
    _check_commands(fitted)
    return _drawing(_split_single_curve_contours(fitted), precision)


def svg_to_inline_ass(
    svg_text: str, *, font_size: int = 48, scale_em: float = 0.92,
    primary_color: str | None = None, outline_color: str | None = None,
    bord: float = 1.5, blur: float = 0.0, baseline_offset: int | None = None,
) -> dict[str, Any]:
    """Fit an icon to the line's font size without positioning the whole ASS event."""
    font_px, em = _finite(font_size, "字号"), _finite(scale_em, "字高比例")
    height = max(8.0, _finite(font_px * em, "行内图标高度"))
    bord, blur = _finite(bord, "描边"), _finite(blur, "模糊")
    if min(bord, blur) < 0:
        raise ValueError("描边和模糊不能为负")
    baseline = round(-height * 0.14) if baseline_offset is None else baseline_offset
    if type(baseline) is not int or not -(2**31) <= baseline < 2**31:
        raise ValueError("行内图标基线偏移必须为有效的整数像素")
    commands, count = _geometry(svg_text)
    x, y, right, bottom = _bounds(commands)
    dx, dy = _finite(right - x, "SVG 包围盒宽度"), _finite(bottom - y, "SVG 包围盒高度")
    if dy <= 0:
        raise ValueError("SVG 行内图标的几何高度必须大于零")
    scale = _finite(height / dy, "SVG 适配比例")
    width = _finite(dx * scale, "行内图标宽度")
    drawing = _normalised_drawing(commands, x, y, scale, precision=3)
    tags = [r"\p1", fr"\pbo{baseline}", fr"\bord{_format_number(bord, 3)}"]
    if blur:
        tags.append(fr"\blur{_format_number(blur, 3)}")
    if primary_color is not None:
        tags.append(fr"\1c{_color(primary_color)}")
    if outline_color is not None:
        tags.append(fr"\3c{_color(outline_color)}")
    tags.append(r"\shad0")
    return {"ass_inline": "{" + "".join(tags) + "}" + drawing + r"{\p0\r}",
            "drawing": drawing, "scaled_size": [width, height], "shape_count": count}


def svg_to_ass_override(
    svg_text: str, *, target_x: float = 960.0, target_y: float = 540.0,
    max_width: float = 320.0, max_height: float = 320.0,
    primary_color: str | None = None, outline_color: str | None = None,
    bord: float = 0.0, blur: float = 0.0, an: int = 7,
) -> dict[str, Any]:
    """Fit SVG geometry in a centered box and emit one ASS drawing override.

    This is a geometry conversion, not an SVG renderer: CSS, paint, external
    resources, viewBox/viewport clipping and unsupported node types are not
    evaluated. Explicit ASS color options apply to the whole drawing.
    """
    x, y = _finite(target_x, "目标横坐标"), _finite(target_y, "目标纵坐标")
    width, height = _finite(max_width, "最大宽度"), _finite(max_height, "最大高度")
    bord, blur = _finite(bord, "描边"), _finite(blur, "模糊")
    if min(width, height) <= 0 or min(bord, blur) < 0:
        raise ValueError("SVG 目标尺寸必须为正数，描边和模糊不能为负")
    if type(an) is not int or an not in range(1, 10):
        raise ValueError("ASS 对齐方式必须为 1 到 9 的整数")
    commands, shape_count = _geometry(svg_text)
    min_x, min_y, max_x, max_y = bounds = _bounds(commands)
    dx, dy = _finite(max_x - min_x, "SVG 包围盒宽度"), _finite(max_y - min_y, "SVG 包围盒高度")
    if not dx and not dy:
        raise ValueError("SVG 图形包围盒为空")
    scale = min(width / dx if dx else math.inf, height / dy if dy else math.inf)
    _finite(scale, "SVG 适配比例")
    w, h = dx * scale, dy * scale
    drawing = _normalised_drawing(commands, min_x, min_y, scale, precision=1)
    col, row = (an - 1) % 3, (an - 1) // 3
    ax, ay = round(x + (col - 1) * w / 2), round(y + (1 - row) * h / 2)
    tags = [fr"\an{an}", fr"\pos({ax},{ay})"]
    if primary_color is not None:
        tags.append(fr"\1c{_color(primary_color)}")
    if outline_color is not None:
        tags.append(fr"\3c{_color(outline_color)}")
    if bord:
        tags.append(fr"\bord{_format_number(bord, 3)}")
    if blur:
        tags.append(fr"\blur{_format_number(blur, 3)}")
    prefix = "{" + "".join(tags) + r"\p1}"
    return {"ass_text": prefix + drawing + r"{\p0}", "drawing": drawing,
            "prefix_tags": prefix, "bounds": bounds, "scaled_size": [round(w, 1), round(h, 1)],
            "shape_count": shape_count}