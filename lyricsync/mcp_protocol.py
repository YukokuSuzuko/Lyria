"""Tool catalogue and argument validation for the Lyria STUDIO MCP bridge."""

from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import dataclass
from typing import Any


class McpToolError(Exception):
    """A tool or dispatcher error that an MCP client can act on."""

    def __init__(
        self,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = details


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    read_only: bool
    destructive: bool
    input_schema: dict[str, Any]

    def to_mcp_tool(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": deepcopy(self.input_schema),
            "annotations": {
                "readOnlyHint": self.read_only,
                "destructiveHint": self.destructive,
                "idempotentHint": False,
                "openWorldHint": False,
            },
        }


def _object(properties=None, required=(), **constraints):
    return {
        "type": "object",
        "properties": {} if properties is None else properties,
        "required": list(required),
        "additionalProperties": False,
        **constraints,
    }


def _integer(minimum, maximum=None, **options):
    schema = {"type": "integer", "minimum": minimum, **options}
    if maximum is not None:
        schema["maximum"] = maximum
    return schema


def _number(minimum, maximum, **options):
    return {"type": "number", "minimum": minimum, "maximum": maximum, **options}


def _array(items, maximum):
    return {"type": "array", "items": items, "minItems": 1, "maxItems": maximum}


def _enum(*values, **options):
    return {"type": "string", "enum": list(values), **options}


def _any_field(*names):
    return [{"required": [name]} for name in names]


def _action_rule(action, minimum, maximum):
    properties = {"cue_ids": {"minItems": minimum, "maxItems": maximum}}
    if action != "split":
        properties.update(split_time=False, split_char_index=False)
    return {
        "if": {"properties": {"action": {"const": action}}},
        "then": {"properties": properties},
    }


_TEXT = {"type": "string"}
_ID = {"type": "string", "minLength": 1}
_SECONDS = {"type": "number", "minimum": 0}
_FRAME = {"type": "integer", "minimum": 1}
_BOOL = {"type": "boolean"}
_COLOR_HEX = {"type": "string", "minLength": 7, "maxLength": 7}
_CUE_IDS = _array(_ID, 200)
_EDIT = _object(
    {
        "cue_id": _ID, "text": _TEXT, "start": _SECONDS, "end": _SECONDS,
        "speaker_id": _TEXT, "style_name": _TEXT, "confirmed": _BOOL,
    },
    required=("cue_id",),
    minProperties=2,
)


TOOL_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        "lyria_get_project_summary",
        "读取工程路径、视频时长（秒）、FPS、分辨率、句段状态计数、工作流和舞台。",
        read_only=True, destructive=False, input_schema=_object(),
    ),
    ToolSpec(
        "lyria_list_cues",
        "分页浏览字幕句段（cue），可按状态和 speaker_id 筛选。offset 从 0 开始，每页 1 至 200 句。",
        read_only=True, destructive=False,
        input_schema=_object({
            "offset": _integer(0, default=0), "limit": _integer(1, 200, default=50),
            "filter": _enum("all", "unconfirmed", "confirmed", "locked", "untimed",
                            "overlap", "ignored", default="all"),
            "speaker_id": _TEXT,
            "collapse_fx_layers": {**_BOOL, "default": False},
        }),
    ),
    ToolSpec(
        "lyria_get_cue",
        "按非空 cue_id 读取句段的原词、译文、展示文本、起止帧与秒数、说话人、样式和告警。",
        read_only=True, destructive=False,
        input_schema=_object({"cue_id": _ID}, required=("cue_id",)),
    ),
    ToolSpec(
        "lyria_search_cues",
        "按关键词或正则（regex）搜索歌词、译文和说话人，也可按时间（秒）检索。"
        "至少给出 query、time_from、time_to 之一，最多返回 100 句。",
        read_only=True, destructive=False,
        input_schema=_object({
            "query": _TEXT, "regex": {**_BOOL, "default": False},
            "time_from": _SECONDS, "time_to": _SECONDS, "limit": _integer(1, 100, default=30),
        }, anyOf=_any_field("query", "time_from", "time_to")),
    ),
    ToolSpec(
        "lyria_check_issues",
        "巡检字幕重叠、异常时长、未打轴、空文本、中文超行和原词或译文缺失。"
        "时长阈值单位为秒，max_chars_per_line 单位为字符。",
        read_only=True, destructive=False,
        input_schema=_object({
            "max_chars_per_line": _integer(10, 200, default=28),
            "min_duration": {"type": "number", "minimum": 0.05, "default": 0.3},
            "max_duration": {"type": "number", "minimum": 1.0, "default": 12.0},
        }),
    ),
    ToolSpec(
        "lyria_list_speakers_and_styles",
        "列出当前工程的说话人（speaker）、可用字幕样式和 ASS 样式参数摘要。",
        read_only=True, destructive=False, input_schema=_object(),
    ),
    ToolSpec(
        "lyria_get_playback_state",
        "读取播放状态、当前帧、秒数、总帧数，以及当前选中的 cue_id 和多选 cue_ids。",
        read_only=True, destructive=False, input_schema=_object(),
    ),
    ToolSpec(
        "lyria_get_history_summary",
        "读取最近的撤销（undo）与重做（redo）记录标签，limit 范围为 1 至 100。",
        read_only=True, destructive=False,
        input_schema=_object({"limit": _integer(1, 100, default=20)}),
    ),
    ToolSpec(
        "lyria_preview_export",
        "只读预览 ASS、SRT 或 LRC 字幕片段及导出告警，可选择双语和草稿。max_lines 为 10 至 500 行。",
        read_only=True, destructive=False,
        input_schema=_object({
            "format": _enum("ass", "srt", "lrc"), "bilingual": {**_BOOL, "default": True},
            "include_draft": {**_BOOL, "default": False}, "max_lines": _integer(10, 500, default=80),
        }, required=("format",)),
    ),
    ToolSpec(
        "lyria_update_cue_text",
        "修改 cue_id 的展示文本并记录撤销。text 必填，空串可清空文本。clear_override 为真时还原初始文本。",
        read_only=False, destructive=False,
        input_schema=_object({
            "cue_id": _ID, "text": _TEXT, "clear_override": {**_BOOL, "default": False},
        }, required=("cue_id", "text")),
    ),
    ToolSpec(
        "lyria_update_cue_time",
        "按秒（start/end）或按精确帧号（start_frame/end_frame，从 1 开始）修改 cue_id 的时间边界。"
        "seconds 与 frames 不可混用；也可用 clear_timing=true 清除时间轴。",
        read_only=False, destructive=False,
        input_schema=_object({
            "cue_id": _ID, "start": _SECONDS, "end": _SECONDS,
            "start_frame": _FRAME, "end_frame": _FRAME,
            "clear_timing": {**_BOOL, "default": False},
        }, required=("cue_id",), anyOf=[
            *_any_field("start", "end", "start_frame", "end_frame"),
            {"required": ["clear_timing"], "properties": {"clear_timing": {"const": True}}},
        ]),
    ),
    ToolSpec(
        "lyria_batch_update_cues",
        "将 1 至 200 项 edits 合为一个撤销步骤。每项需含 cue_id 和至少一个修改字段，"
        "起止时间以秒计，同传时 end 必须大于 start。",
        read_only=False, destructive=False,
        input_schema=_object({
            "edits": _array(_EDIT, 200), "history_label": {**_TEXT, "default": "AI 批量修改字幕"},
        }, required=("edits",)),
    ),
    ToolSpec(
        "lyria_confirm_cues",
        "对 1 至 200 个 cue_ids 设置确认状态，confirmed=false 表示取消确认。",
        read_only=False, destructive=False,
        input_schema=_object({"cue_ids": _CUE_IDS, "confirmed": {**_BOOL, "default": True}},
                             required=("cue_ids",)),
    ),
    ToolSpec(
        "lyria_set_cue_lock",
        "用 locked 锁定或解锁 1 至 200 个 cue_ids。锁定句受文本、时间和结构编辑保护。",
        read_only=False, destructive=False,
        input_schema=_object({"cue_ids": _CUE_IDS, "locked": _BOOL}, required=("cue_ids", "locked")),
    ),
    ToolSpec(
        "lyria_assign_speaker_or_style",
        "为 1 至 200 个 cue_ids 指定 speaker_id、style_name 或两者。空 speaker_id 表示默认说话人。",
        read_only=False, destructive=False,
        input_schema=_object({
            "cue_ids": _CUE_IDS, "speaker_id": _TEXT, "style_name": _TEXT,
        }, required=("cue_ids",), anyOf=_any_field("speaker_id", "style_name")),
    ),
    ToolSpec(
        "lyria_add_cue",
        "新增空白或带文本的句段，可用 after_cue_id 指定插入位置，或按 start/end（秒）与 start_frame/end_frame（精确帧号）"
        "自动排入时间顺序。秒数与帧号均需成对给出且不可混用。",
        read_only=False, destructive=False,
        input_schema=_object({
            "after_cue_id": _TEXT, "text": {**_TEXT, "default": ""},
            "start": _SECONDS, "end": _SECONDS,
            "start_frame": _FRAME, "end_frame": _FRAME,
            "speaker_id": _TEXT, "style_name": _TEXT,
        }, dependentRequired={
            "start": ["end"], "end": ["start"],
            "start_frame": ["end_frame"], "end_frame": ["start_frame"],
        }),
    ),
    ToolSpec(
        "lyria_split_or_merge_cues",
        "拆分（split）1 句、合并（merge）相邻的 2 至 50 句，或删除（delete）1 至 100 句。"
        "拆分可给出 split_time（秒）或 split_char_index（至少 1）。锁定句不能拆合或删除。",
        read_only=False, destructive=True,
        input_schema=_object({
            "action": _enum("split", "merge", "delete"), "cue_ids": _array(_ID, 100),
            "split_time": _SECONDS, "split_char_index": _integer(1),
        }, required=("action", "cue_ids"), allOf=[
            _action_rule("split", 1, 1), _action_rule("merge", 2, 50), _action_rule("delete", 1, 100),
        ]),
    ),
    ToolSpec(
        "lyria_seek_and_select",
        "按 cue_id 选择句段，或按 time_seconds（秒）或 frame（帧号）跳转。至少给出一项，秒与帧号互斥。",
        read_only=False, destructive=False,
        input_schema=_object({"cue_id": _TEXT, "time_seconds": _SECONDS, "frame": _integer(0)},
                             anyOf=_any_field("cue_id", "time_seconds", "frame"),
                             **{"not": {"required": ["time_seconds", "frame"]}}),
    ),
    ToolSpec(
        "lyria_undo_or_redo",
        "对当前工程执行撤销（undo）或重做（redo），steps 为 1 至 20 步。",
        read_only=False, destructive=True,
        input_schema=_object({"action": _enum("undo", "redo"), "steps": _integer(1, 20, default=1)},
                             required=("action",)),
    ),
    ToolSpec(
        "lyria_get_settings",
        "读取当前工程全局字幕位置、对齐、字体字号、预览开关（含 libass 实时预览）、OCR 与阶段设置。",
        read_only=True, destructive=False, input_schema=_object(),
    ),
    ToolSpec(
        "lyria_update_settings",
        "修改工程全局字幕设置（如顶部 12 点位/底部/自定义位置、九宫格对齐、字体字号、预览与 libass 开关、阶段切换），支持一步撤销。",
        read_only=False, destructive=False,
        input_schema=_object({
            "subtitle_position": _enum("bottom", "top", "custom"),
            "subtitle_alignment": _integer(1, 9),
            "subtitle_height_percent": {"type": "number", "minimum": 0, "maximum": 100},
            "subtitle_horizontal_percent": {"type": "number", "minimum": 0, "maximum": 100},
            "font": _ID,
            "font_size": _integer(8, 512),
            "subtitle_preview": _BOOL,
            "libass_preview": _BOOL,
            "language": _ID,
            "stage": _enum("import", "ocr", "review", "export", "qc"),
        }, minProperties=1),
    ),
    ToolSpec(
        "lyria_upsert_style",
        "创建或更新命名样式（支持基础字体/字号/颜色与完整 23 字段 ASS 描边、阴影、旋转、缩放、对齐、边距等参数），可选设为当前样式。",
        read_only=False, destructive=False,
        input_schema=_object({
            "style_id": _TEXT, "name": _ID, "font": _ID, "size": _integer(8, 512),
            "color": _COLOR_HEX, "bold": _BOOL, "italic": _BOOL,
            "outline_color": _TEXT, "back_color": _TEXT, "secondary_color": _TEXT,
            "underline": _BOOL, "strikeout": _BOOL,
            "scale_x": {"type": "number", "minimum": 1, "maximum": 1000},
            "scale_y": {"type": "number", "minimum": 1, "maximum": 1000},
            "spacing": {"type": "number", "minimum": -100, "maximum": 200},
            "angle": {"type": "number", "minimum": -3600, "maximum": 3600},
            "border_style": _integer(1, 3),
            "outline": {"type": "number", "minimum": 0, "maximum": 100},
            "shadow": {"type": "number", "minimum": 0, "maximum": 100},
            "alignment": _integer(1, 9),
            "margin_l": _integer(0, 2000), "margin_r": _integer(0, 2000), "margin_v": _integer(0, 2000),
            "encoding": _integer(0, 255),
            "set_current": {**_BOOL, "default": False},
        }, required=("name",)),
    ),
    ToolSpec(
        "lyria_set_cue_style_overrides",
        "批量设置或清除指定 cue_ids 的单句样式覆盖（font/size/color/bold/italic），遵循锁定保护并记录单步撤销。",
        read_only=False, destructive=False,
        input_schema=_object({
            "cue_ids": _CUE_IDS, "font": _ID, "size": _integer(8, 512),
            "color": _COLOR_HEX, "bold": _BOOL, "italic": _BOOL,
            "clear": {**_BOOL, "default": False},
        }, required=("cue_ids",), anyOf=_any_field("font", "size", "color", "bold", "italic", "clear")),
    ),
    ToolSpec(
        "lyria_set_cue_ass_effects",
        "批量设置或清除指定 cue_ids 的 ASS 特效标签（如 {\\\\fad(200,200)\\\\frz12}、layer 与 effect），实时作用于 libass 预览与 ASS 导出。",
        read_only=False, destructive=False,
        input_schema=_object({
            "cue_ids": _CUE_IDS, "prefix_tags": _TEXT, "layer": _integer(0, 999),
            "effect": _TEXT, "clear": {**_BOOL, "default": False},
            "offset_x": _number(-4000, 4000), "offset_y": _number(-4000, 4000),
        }, required=("cue_ids",), anyOf=_any_field("prefix_tags", "layer", "effect", "clear", "offset_x", "offset_y")),
    ),
    ToolSpec(
        "lyria_run_app_command",
        "调用受白名单保护的 Lyria 桌面应用指令（如切换页面、过滤视图、填充空档、触发导出等）。",
        read_only=False, destructive=False,
        input_schema=_object({
            "command": _ID,
            "payload": {"type": "object"},
        }, required=("command",)),
    ),
    ToolSpec(
        "lyria_execute_python",
        "高级开发者接口：在 Qt 主线程上下文执行 Python 代码（默认禁用，需同时开启允许高级脚本、可写模式并配置访问令牌，执行前自动压入撤销点）。",
        read_only=False, destructive=True,
        input_schema=_object({
            "code": _ID,
            "history_label": {**_TEXT, "default": "MCP 高级脚本执行"},
        }, required=("code",)),
    ),
    ToolSpec(
        "lyria_list_fx_presets",
        "列出 ASS 特效与 SVG 绘图预设，可按类别筛选。",
        read_only=True, destructive=False,
        input_schema=_object({
            "category": {**_enum("all", "glow", "grad", "fad", "trans", "clip", "svg"), "default": "all"},
        }),
    ),
    ToolSpec(
        "lyria_duplicate_cues_as_layer",
        "将指定字幕复制到 ASS 图层，可设置偏移、覆盖标签及选择新字幕。",
        read_only=False, destructive=False,
        input_schema=_object({
            "cue_ids": _CUE_IDS, "target_layer": _integer(0, 999, default=0),
            "top_layer": _integer(0, 999, default=1),
            "offset_x": _number(-4000, 4000, default=0),
            "offset_y": _number(-4000, 4000, default=0),
            "prefix_tags": _TEXT, "effect": _TEXT, "select_new": {**_BOOL, "default": True},
        }, required=("cue_ids",)),
    ),
    ToolSpec(
        "lyria_apply_ass_fx",
        "对选中、指定或全曲字幕应用 ASS 特效或预设，也可清除发光层。",
        read_only=False, destructive=False,
        input_schema=_object({
            "category": _enum("glow", "grad", "fad", "trans", "clip", "preset", "clear_glow"),
            "scope": {**_enum("selected", "cue_ids", "all"), "default": "selected"},
            "cue_ids": _CUE_IDS, "preset_id": _TEXT,
            "blur": _number(0, 100), "bord": _number(0, 100),
            "glow_color": _COLOR_HEX, "glow_alpha": _integer(0, 255),
            "offset_x": _number(-4000, 4000), "offset_y": _number(-4000, 4000),
            "start_color": _COLOR_HEX, "end_color": _COLOR_HEX,
            "grad_mode": _enum("char_1c", "char_3c", "time"),
            "fade_in_ms": _integer(0, 60000), "fade_out_ms": _integer(0, 60000),
            "pos_x": _number(-4000, 8000), "pos_y": _number(-4000, 8000),
            "move_x1": _number(-4000, 8000), "move_y1": _number(-4000, 8000),
            "move_x2": _number(-4000, 8000), "move_y2": _number(-4000, 8000),
            "org_x": _number(-4000, 8000), "org_y": _number(-4000, 8000),
            "frx": _number(-3600, 3600), "fry": _number(-3600, 3600), "frz": _number(-3600, 3600),
            "fax": _number(-20, 20), "fay": _number(-20, 20),
            "fscx": _number(1, 1000), "fscy": _number(1, 1000),
            "clip_x1": _number(-4000, 8000), "clip_y1": _number(-4000, 8000),
            "clip_x2": _number(-4000, 8000), "clip_y2": _number(-4000, 8000),
            "clip_inverse": _BOOL,
        }, required=("category",)),
    ),
    ToolSpec(
        "lyria_insert_svg_vector_cue",
        "将 SVG 文本或内置预设转换为 ASS 矢量绘图，插入字幕或替换指定字幕。",
        read_only=False, destructive=False,
        input_schema=_object({
            "svg_text": _TEXT, "svg_preset": _ID, "cue_id": _ID, "after_cue_id": _ID,
            "start": _SECONDS, "end": _SECONDS,
            "target_x": _number(-4000, 8000, default=960),
            "target_y": _number(-4000, 8000, default=540),
            "max_width": _number(8, 3840, default=320), "max_height": _number(8, 2160, default=320),
            "primary_color": _COLOR_HEX, "outline_color": _COLOR_HEX,
            "bord": _number(0, 100, default=0), "blur": _number(0, 100, default=0),
            "layer": _integer(0, 999, default=0),
        }, anyOf=_any_field("svg_text", "svg_preset")),
    ),
    ToolSpec(
        "lyria_list_layer_groups",
        "查询同轴同文合并后的特效图层分组（用于隐藏特效层模式展示与联动核对）。",
        read_only=True, destructive=False,
        input_schema=_object({"include_singletons": {**_BOOL, "default": False}}),
    ),
    ToolSpec(
        "lyria_probe_video_encoders",
        "探测当前电脑可用的 FFmpeg 与硬件加速视频编码器（NVENC / AMF / QSV / libx264 / libx265）。",
        read_only=True, destructive=False,
        input_schema=_object({
            "codec_family": _enum("h264", "hevc", default="h264"),
            "force_refresh": {**_BOOL, "default": False},
        }),
    ),
    ToolSpec(
        "lyria_export_hardsub_video",
        "调用内置 FFmpeg + libass 将全部 ASS 特效与矢量图层硬字幕压制到新视频文件（支持硬件加速自动回退）。",
        read_only=False, destructive=False,
        input_schema=_object({
            "output_path": _ID,
            "video_path": _TEXT,
            "container": _enum("mp4", "mkv", default="mp4"),
            "encoder": _enum("auto", "h264_nvenc", "hevc_nvenc", "h264_amf", "hevc_amf",
                             "h264_qsv", "hevc_qsv", "libx264", "libx265", default="auto"),
            "codec_family": _enum("h264", "hevc", default="h264"),
            "quality": _enum("high", "balanced", "compact", default="balanced"),
            "audio_mode": _enum("auto", "copy", "aac", "none", default="auto"),
            "draft": {**_BOOL, "default": False},
            "skip_missing_times": {**_BOOL, "default": False},
        }, required=("output_path",)),
    ),
)
TOOL_SPEC_MAP: dict[str, ToolSpec] = {spec.name: spec for spec in TOOL_SPECS}


def get_tool_spec(name: str) -> ToolSpec | None:
    return TOOL_SPEC_MAP.get(name)


_JSON_TYPES = {
    "object": dict, "array": list, "string": str, "boolean": bool,
    "integer": int, "number": (int, float),
}


def _invalid(path: str, message: str) -> McpToolError:
    return McpToolError("INVALID_ARGUMENTS", f"{path}: {message}")


def _matches(schema, value, path):
    try:
        _validate(schema, value, path)
    except McpToolError:
        return False
    return True


def _validate_object(schema, value, path):
    properties = schema.get("properties", {})
    for key in schema.get("required", ()):
        if key not in value:
            raise _invalid(path, f"缺少必填字段 {key}")
    if schema.get("additionalProperties") is False:
        for key in value:
            if key not in properties:
                raise _invalid(path, f"未知字段 {key!r}")
    if len(value) < schema.get("minProperties", 0):
        raise _invalid(path, "除 cue_id 外至少需要一个修改字段")

    result = value.copy()
    for key, field in properties.items():
        if key in value:
            result[key] = _validate(field, value[key], f"{path}.{key}")
        elif isinstance(field, dict) and "default" in field:
            result[key] = field["default"]

    alternatives = schema.get("anyOf")
    if alternatives and not any(_matches(option, value, path) for option in alternatives):
        keys = ", ".join(option["required"][0] for option in alternatives)
        raise _invalid(path, f"至少提供一个有效选项（{keys}）")
    if "not" in schema and _matches(schema["not"], value, path):
        raise _invalid(path, f"不可同时提供 {', '.join(schema['not']['required'])}")
    for key, dependencies in schema.get("dependentRequired", {}).items():
        if key in value and not all(other in value for other in dependencies):
            raise _invalid(path, f"{key} 需要同时提供 {', '.join(dependencies)}")
    for condition in schema.get("allOf", ()):
        if _matches(condition["if"], value, path):
            _validate(condition["then"], value, path)

    # Standard JSON Schema cannot compare two numeric properties.
    if "start" in properties and "start" in result and "end" in result and result["end"] <= result["start"]:
        raise _invalid(path, "end 必须大于 start（以秒为单位）")
    if "start_frame" in properties and "start_frame" in result and "end_frame" in result and result["end_frame"] < result["start_frame"]:
        raise _invalid(path, "end_frame 不能小于 start_frame")
    if ("start" in properties and "start_frame" in properties
            and any(k in result for k in ("start", "end"))
            and any(k in result for k in ("start_frame", "end_frame"))):
        raise _invalid(path, "秒数（start/end）与帧号（start_frame/end_frame）不可混用")
    return result


def _validate(schema, value, path):
    """Validate the JSON Schema keywords used by this catalogue, applying scalar defaults."""
    if schema is False:
        raise _invalid(path, "当前 action 不允许此字段")
    kind = schema.get("type")
    if kind and (not isinstance(value, _JSON_TYPES[kind])
                 or (kind in ("integer", "number") and isinstance(value, bool))):
        raise _invalid(path, f"需要 {kind}")
    if isinstance(value, float) and not math.isfinite(value):
        raise _invalid(path, "数值必须有限")
    if "const" in schema and value != schema["const"]:
        raise _invalid(path, f"需要 {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        raise _invalid(path, f"有效选项为 {', '.join(schema['enum'])}")
    if "minimum" in schema and value < schema["minimum"]:
        raise _invalid(path, f"最小值为 {schema['minimum']}")
    if "maximum" in schema and value > schema["maximum"]:
        raise _invalid(path, f"最大值为 {schema['maximum']}")
    if isinstance(value, dict):
        return _validate_object(schema, value, path)
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or ("maxItems" in schema and len(value) > schema["maxItems"]):
            raise _invalid(path, f"需要 {schema['minItems']} 至 {schema['maxItems']} 项")
        if "items" in schema:
            return [_validate(schema["items"], item, f"{path}[{i}]") for i, item in enumerate(value)]
    if isinstance(value, str) and len(value) < schema.get("minLength", 0):
        raise _invalid(path, "字符串不能为空")
    return value


def validate_tool_arguments(name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
    spec = get_tool_spec(name)
    if spec is None:
        raise McpToolError("UNKNOWN_TOOL", f"未知工具 {name!r}")
    return _validate(spec.input_schema, {} if arguments is None else arguments, "arguments")
