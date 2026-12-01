"""Contract and public-entry-point tests for the ASS style and document engine."""

from dataclasses import replace

import pytest

from lyricsync.ass_document import (
    ASS_EVENT_FIELDS, AssDocument, AssEvent, AssSection, build_ass_document, build_ass_text,
    format_ass_time, parse_ass_text, parse_ass_time, serialize_ass,
)
from lyricsync.ass_styles import (
    ASS_STYLE_FIELDS, AssStyle, ass_color_to_rgba, normalize_ass_color, rgba_to_ass_color,
)


@pytest.mark.parametrize(("source", "rgb", "alpha", "normalized"), [
    ("&H00FFFFFF", "#FFFFFF", 0, "&H00FFFFFF"),
    ("&H80112233", "#332211", 128, "&H80112233"),
    ("&HFFFFFFFF", "#FFFFFF", 255, "&HFFFFFFFF"),
    ("&h112233&", "#332211", 0, "&H00112233"),
    ("&haBcDeF12&", "#12EFCD", 171, "&HABCDEF12"),
    ("16777215", "#FFFFFF", 0, "&H00FFFFFF"),
    ("3351057", "#112233", 0, "&H00332211"),
    ("-2147483648", "#000000", 128, "&H80000000"),
    ("4294967295", "#FFFFFF", 255, "&HFFFFFFFF"),
    ("-1", "#FFFFFF", 255, "&HFFFFFFFF"),
])
def test_color_conversions(source, rgb, alpha, normalized):
    assert ass_color_to_rgba(source) == (rgb, alpha)
    assert rgba_to_ass_color(rgb.lower(), alpha) == normalized
    assert normalize_ass_color(source) == normalized


@pytest.mark.parametrize("value", [
    "", "#112233", "&H1", "&H1234567", "&H123456789", "&H00GG2233", "0x112233",
    "1.5", "-2147483649", "4294967296", None, True,
])
def test_invalid_ass_color_has_chinese_error(value):
    with pytest.raises(ValueError, match="颜色"):
        ass_color_to_rgba(value)


@pytest.mark.parametrize(("rgb", "alpha"), [
    ("123456", 0), ("#123", 0), ("#12xz00", 0), (None, 0),
    ("#ABCDEF", -1), ("#ABCDEF", 256), ("#ABCDEF", True), ("#ABCDEF", 1.0),
])
def test_invalid_rgb_or_alpha(rgb, alpha):
    with pytest.raises(ValueError):
        rgba_to_ass_color(rgb, alpha)


def test_23_style_fields_and_canonical_spelling():
    expected_order = (
        "Name Fontname Fontsize PrimaryColour SecondaryColour OutlineColour BackColour "
        "Bold Italic Underline StrikeOut ScaleX ScaleY Spacing Angle BorderStyle "
        "Outline Shadow Alignment MarginL MarginR MarginV Encoding"
    ).split()
    assert list(ASS_STYLE_FIELDS) == expected_order
    source = (
        "Style: 歌词,Noto Sans CJK SC,47.5,&h80112233&,16777215,&H302010,-1,"
        "-1,1,true,YES,120,85.25,-1.125,15.5,3,2.75,0.125,9,11,22,33,134"
    )
    style = AssStyle.from_ass_line(source)
    expected = {
        "name": "歌词", "fontname": "Noto Sans CJK SC", "fontsize": 47.5,
        "primary_colour": "&H80112233", "secondary_colour": "&H00FFFFFF",
        "outline_colour": "&H00302010", "back_colour": "&HFFFFFFFF",
        "bold": True, "italic": True, "underline": True, "strikeout": True,
        "scale_x": 120.0, "scale_y": 85.25, "spacing": -1.125, "angle": 15.5,
        "border_style": 3, "outline": 2.75, "shadow": 0.125, "alignment": 9,
        "margin_l": 11, "margin_r": 22, "margin_v": 33, "encoding": 134, "extra_fields": {},
    }
    assert style.validate() is style
    assert style.to_dict() == expected
    assert AssStyle.from_dict(expected) == style
    canonical = (
        "Style: 歌词,Noto Sans CJK SC,47.5,&H80112233,&H00FFFFFF,&H00302010,&HFFFFFFFF,"
        "-1,-1,-1,-1,120,85.25,-1.125,15.5,3,2.75,0.125,9,11,22,33,134"
    )
    assert style.to_ass_line() == canonical
    assert AssStyle.from_ass_line(canonical) == style


def test_default_style_and_alignment_range():
    assert AssStyle().to_ass_line() == (
        "Style: Default,Microsoft YaHei,48,&H00FFFFFF,&H000000FF,&H00101010,&H80000000,"
        "0,0,0,0,100,100,0,0,1,2,1,2,60,60,55,1"
    )
    for alignment in range(1, 10):
        for border in (1, 3):
            style = AssStyle(alignment=alignment, border_style=border)
            assert AssStyle.from_ass_line(style.to_ass_line()) == style


@pytest.mark.parametrize(("name", "value"), [
    ("name", ""), ("fontname", "   "), ("name", "a" * 81), ("fontname", "x" * 81),
    ("name", "A,B"), ("fontname", "A\rB"), ("name", "A\nB"), ("fontname", "a\x1fb"),
    ("fontsize", True), ("fontsize", 0.99), ("fontsize", 513), ("fontsize", float("nan")),
    ("bold", -1), ("italic", "yes"), ("underline", 0), ("strikeout", 1),
    ("scale_x", 0), ("scale_y", float("inf")), ("spacing", float("nan")), ("angle", True),
    ("border_style", 0), ("border_style", 4), ("border_style", True), ("outline", -1),
    ("shadow", float("inf")), ("alignment", 10), ("alignment", 0), ("alignment", 2.5),
    ("margin_l", -1), ("margin_r", 1.2), ("margin_v", True), ("encoding", -1),
    ("primary_colour", "red"), ("extra_fields", {"X": "line\nbreak"}),
])
def test_style_validation(name, value):
    with pytest.raises(ValueError):
        AssStyle(**{name: value})


def test_custom_style_fields_counts_and_dict_independence():
    columns = ("Extension", "BOLD", "Name")
    style = AssStyle.from_ass_line("Style:  x ,no,Lead", columns)
    assert (style.name, style.fontsize, style.bold) == ("Lead", 48.0, False)
    assert style.extra_fields == {"Extension": " x "}
    assert style.to_ass_line(columns) == "Style:  x ,0,Lead"
    data = style.to_dict()
    copied = AssStyle.from_dict(data)
    data["extra_fields"]["Extension"] = "modified"
    assert style == copied
    assert copied.extra_fields == {"Extension": " x "}
    for invalid in ("Style: x,1", "Style: x,1,Lead,extra", "Other: x,1,Lead", "Style: x,maybe,Lead"):
        with pytest.raises(ValueError):
            AssStyle.from_ass_line(invalid, columns)


def test_legacy_five_fields_and_resolution_defaults():
    legacy = {"font": "思源黑体", "size": 49, "color": "#A1B2C3", "bold": True, "italic": False}
    style = AssStyle.from_legacy_style(legacy, name="字幕")
    assert (style.outline, style.shadow, style.margin_l, style.margin_r, style.margin_v) == (2.0, 1.0, 115, 115, 59)
    assert AssStyle.from_ass_line(style.to_ass_line()).to_legacy_style() == legacy
    small = AssStyle.from_legacy_style(legacy, resolution=(320, 200), alignment=8, margin_l=0, margin_r=4)
    assert (small.alignment, small.outline, small.margin_l, small.margin_r, small.margin_v) == (8, 1.0, 0, 4, 20)
    assert AssStyle.from_legacy_style(legacy, margin_v=0).margin_v == 0
    assert replace(small, fontsize=1.25).to_legacy_style()["size"] == 8
    assert replace(small, fontsize=511.8).to_legacy_style()["size"] == 512


LYRIC = (
    r"  {\fad(200,200)\pos(960,900)\frz15}你好, 세계 🎵\N"
    r"{\k40}歌{\kf60}词\nかな\hالعربية,שיר"
    r"{\p1}m 0 0 l 100 0 100 100 0 100{\p0}  "
)
STYLE_LINE = "  sTyLe : tag α,Yes,&h80112233&,48.123456,Lead,游黑"
DIALOGUE = "Dialogue: 00:00:04,250,A,0:00:00.125,0002,演者,0060," + LYRIC
COMMENT = r"Comment: 0:00:05.0,B,0:00:05.0,00,,0,{\k10}模板, keep  "
SOURCE_LINES = [
    "; 序言", " [Script Info]  ", "; Title: comment", "Title :  练习  ", "ScriptType: v4.00+",
    "!: producer note", "Original Script:", "LyriaIdentityAliases: A:昵称,B:歌手", "PlayDepth: 0", "",
    "[Aegisub Project Garbage]", "Audio File: ../音源.flac", "; keep this",
    "Video File: ../视频.mkv", "Video Position: 200", "Active Line: 3", "",
    "[Aegisub Extradata]", "Data: 1,key,encoded:payload", "",
    "[V4+ Styles]", "; before format", " Format : X-Note, Bold, PrimaryColour, Fontsize, Name, Fontname",
    "; before style", STYLE_LINE, "; after style", "",
    "[Fonts]", "fontname: Embedded.ttf", "!!,@Z", "",
    "[Events]", "!: before format", "Format: End, X-Flag, Start, Layer, Name, MarginL, Text",
    "; before dialogue", DIALOGUE, "; between the events", COMMENT, "!: after comment", "",
    "[Graphics]", "filename: overlay.bmp", "!!graphic,fragment", "[CustomMeta]", "  untouched,元数据  ",
    "Dialogue: text in an unknown section", "; final",
]
SOURCE = "\ufeff" + "\r\n".join(SOURCE_LINES)  # Deliberately no final line break.


def test_document_roundtrip_preserves_structure_extensions_and_payload():
    doc = parse_ass_text(SOURCE)
    assert doc.has_bom and doc.newline == "\r\n"
    assert [s.name for s in doc.sections] == [
        "", "Script Info", "Aegisub Project Garbage", "Aegisub Extradata", "V4+ Styles",
        "Fonts", "Events", "Graphics", "CustomMeta",
    ]
    assert list(doc.script_info.items()) == [
        ("Title", "练习"), ("ScriptType", "v4.00+"), ("Original Script", ""),
        ("LyriaIdentityAliases", "A:昵称,B:歌手"), ("PlayDepth", "0"),
    ]
    assert doc.garbage == {
        "Audio File": "../音源.flac", "Video File": "../视频.mkv", "Video Position": "200", "Active Line": "3",
    }
    assert doc.style_format == ("X-Note", "Bold", "PrimaryColour", "Fontsize", "Name", "Fontname")
    assert doc.event_format == ("End", "X-Flag", "Start", "Layer", "Name", "MarginL", "Text")
    assert doc.styles == [AssStyle(name="Lead", fontname="游黑", fontsize=48.123456, bold=True,
                                   primary_colour="&H80112233", extra_fields={"X-Note": "tag α"})]
    assert doc.events[0] == AssEvent(
        start=0.125, end=4.25, start_raw="0:00:00.125", end_raw="00:00:04,250",
        layer=2, name="演者", margin_l=60, text=LYRIC, extra_fields={"X-Flag": "A"},
    )
    assert doc.events[1].kind == "Comment"
    assert doc.events[1].text == r"{\k10}模板, keep  "
    assert serialize_ass(doc, preserve_raw=True).encode("utf-8") == SOURCE.encode("utf-8")
    normalized = serialize_ass(doc)
    assert normalized == "\n".join(SOURCE_LINES) + "\n"
    again = parse_ass_text(normalized)
    assert (again.script_info, again.garbage, again.styles, again.events, again.sections) == (
        doc.script_info, doc.garbage, doc.styles, doc.events, doc.sections,
    )
    assert serialize_ass(again) == normalized


def test_partial_edit_rewrites_only_the_target_fields():
    doc = parse_ass_text(SOURCE)
    doc.script_info["Title"] = "新标题"
    doc.garbage["Active Line"] = "4"
    doc.set_style(replace(doc.get_style("Lead"), bold=False))
    event = doc.events[0]
    event.end = 6.235
    event.text += r"\Nsecond, part"
    expected = (SOURCE.replace("Title :  练习  ", "Title :  新标题  ")
                .replace("Active Line: 3", "Active Line: 4")
                .replace(",Yes,&h80112233&", ",0,&h80112233&")
                .replace("00:00:04,250,A", "0:00:06.24,A")
                .replace(LYRIC, LYRIC + r"\Nsecond, part"))
    assert serialize_ass(doc, preserve_raw=True) == expected
    again = parse_ass_text(expected)
    assert again.styles[0].fontsize == 48.123456
    assert again.events[0].start_raw == "0:00:00.125"
    assert again.events[0].end == 6.24
    assert again.events[1] == doc.events[1]


def test_original_precision_and_canonical_rounding_are_distinct():
    doc = parse_ass_text(SOURCE)
    style = doc.get_style("Lead")
    assert style.to_ass_line(("Fontsize", "Bold", "PrimaryColour")) == "Style: 48.123,-1,&H80112233"
    assert STYLE_LINE in serialize_ass(doc)
    style.fontsize = 48.123499
    # The edit rounds to the same display value as the original. Comparing formatted
    # strings would silently keep the stale six-decimal source.
    assert STYLE_LINE.replace("48.123456", "48.123") in serialize_ass(doc, preserve_raw=True)
    assert parse_ass_text(serialize_ass(doc)).styles[0].fontsize == 48.123
    doc.events[0].start_raw = None
    assert ",0:00:00.13,0002," in serialize_ass(doc, preserve_raw=True)


@pytest.mark.parametrize("source", [
    "", "\ufeff", "\n", "\r\n\r\n", "\ufeff[Unknown]\r\n x\n\nlast\r",
    " [Unknown] \r\n  untouched  \nNo newline", "\ufeff[Events]\r\n; opaque",
    "[Events]\r\nFormat: Text\nDialogue: a\u2028b\u0085c\r\n",
])
def test_raw_line_endings_empty_files_and_unicode_separators(source):
    assert serialize_ass(parse_ass_text(source), preserve_raw=True) == source


def test_custom_format_with_text_first_middle_and_missing_columns():
    source = (
        "[Events]\nFormat: End, Text, X-Tag, Start\n"
        r"Dialogue: 0:00:10,340,  世界,{\pos(5,6)} 😀  ,flag,0:00:01,1" "\n"
        "Format: Text, Actor, End\nComment: ,leading,and trailing,声优,0:00:09.0\n"
        "Format: Start, Text\nDialogue: 0:00:01.002,start alone\n"
        "Format: Actor, Name, Text\nDialogue: extra,preferred,x\n"
        "Format: Start, End, X\nDialogue: 0:00:00,5,0:00:01,25,only\n"
    )
    doc = parse_ass_text(source)
    a, b, c, d, e = doc.events
    assert (a.text, a.start, a.end, a.extra_fields) == (r"  世界,{\pos(5,6)} 😀  ", 1.1, 10.34, {"X-Tag": "flag"})
    assert (b.text, b.name, b.kind) == (",leading,and trailing", "声优", "Comment")
    assert c.start == c.end == 1.002 and c.end_raw is None
    assert d.name == "preferred" and d.extra_fields == {"Actor": "extra"}
    assert (e.start, e.end, e.text, e.extra_fields) == (0.5, 1.25, "", {"X": "only"})
    assert serialize_ass(doc) == source
    a.text = r",A,B\N{\k10}歌,"
    b.name = "ナナ"
    expected = source.replace(r"  世界,{\pos(5,6)} 😀  ", a.text).replace("声优", "ナナ")
    assert serialize_ass(doc) == expected
    assert parse_ass_text(expected).events == doc.events


def test_metadata_duplicate_keys_deletion_and_append_keep_comment_order():
    source = (
        "[Script Info]\nTitle: first\n; note\nTitle: last\nToDelete: a\n\n"
        "[Aegisub Project Garbage]\nActive Line: 1\n!: hidden\n"
        "[Script Info]\nToDelete: b\nForeign: v\n; tail\n\n[Fonts]\nfontname: keep\n"
    )
    doc = parse_ass_text(source)
    assert doc.script_info == {"Title": "last", "ToDelete": "b", "Foreign": "v"}
    assert serialize_ass(doc) == source
    doc.script_info["Title"] = "new"
    del doc.script_info["ToDelete"]
    doc.script_info["Added"] = "UTF-8 值"
    doc.garbage["Video Position"] = "0"
    expected = (source.replace("Title: last", "Title: new").replace("ToDelete: a\n", "")
                .replace("ToDelete: b\n", "").replace("; tail\n", "; tail\nAdded: UTF-8 值\n")
                .replace("!: hidden\n", "!: hidden\nVideo Position: 0\n"))
    assert serialize_ass(doc) == expected
    assert parse_ass_text(expected).script_info == doc.script_info


def test_row_edits_across_format_changes_and_repeated_sections():
    source = (
        "[Events]\nFormat: Start, End, Text\nDialogue: 0:00:00.1,0:00:00.2,一\n; anchor\n"
        "[Custom]\nkeep\n[Events]\nFormat: Text, X-Flag\nComment: 二,二,tag\n; end\n"
    )
    doc = parse_ass_text(source)
    first, second = doc.events
    assert second.text == "二,二"
    doc.events[:] = [second]
    assert serialize_ass(doc) == source.replace("Dialogue: 0:00:00.1,0:00:00.2,一\n", "")
    doc.events[:] = [second, first]
    reordered = parse_ass_text(serialize_ass(doc))
    assert reordered.events == [second, first]
    assert serialize_ass(reordered).count("; anchor") == 1
    doc.events[:] = [first, AssEvent(text="插入,comma"), second]
    again = parse_ass_text(serialize_ass(doc))
    assert [e.text for e in again.events] == ["一", "插入,comma", "二,二"]
    assert again.events[-1] == second
    doc.events.clear()
    assert serialize_ass(doc).splitlines() == [
        "[Events]", "Format: Start, End, Text", "; anchor", "[Custom]", "keep",
        "[Events]", "Format: Text, X-Flag", "; end",
    ]


def test_multiple_style_formats_and_same_name_replacement():
    source = (
        "[V4+ Styles]\nFormat: Name, WeightHint\nStyle: One,L\n; anchor\n"
        "Format: Angle, Name\nStyle: -0.234567,Two\n"
    )
    doc = parse_ass_text(source)
    assert doc.get_style("none") is None
    doc.set_style(AssStyle(name="One", extra_fields={"WeightHint": "B"}))
    doc.set_style(AssStyle(name="Three", angle=12.5))
    assert doc.get_style("Three").angle == 12.5
    assert serialize_ass(doc) == source.replace("One,L", "One,B") + "Style: 12.5,Three\n"
    doc.styles.pop(0)
    restored = parse_ass_text(serialize_ass(doc))
    assert [s.name for s in restored.styles] == ["Two", "Three"]
    assert restored.styles[0].angle == -0.234567


def test_format_mutation_reorders_authoritative_values_and_extra_columns():
    doc = parse_ass_text("[Events]\nFormat: Start, End, X, Text\nComment: 0:00:01,125,0:00:02.5,ok,A,B\n")
    doc.event_format = ("X", "Text", "End", "Start")
    expected = "[Events]\nFormat: X, Text, End, Start\nComment: ok,A,B,0:00:02.5,0:00:01,125\n"
    assert serialize_ass(doc) == expected
    assert parse_ass_text(expected).events == doc.events
    doc.events[0].extra_fields["X"] = "改"
    assert "Comment: 改,A,B," in serialize_ass(doc)


def test_edits_to_omitted_columns_survive_without_reformatting_other_rows():
    source = (
        "[V4+ Styles]\nFormat: Name\nStyle: Lead\n; keep\nStyle: Other\n"
        "[Events]\nFormat: Text\nDialogue: original\n; anchor\nDialogue: intact\n"
    )
    doc = parse_ass_text(source)
    doc.styles[0].italic = True
    doc.events[0].name = "歌手"
    doc.events[0].extra_fields["Producer"] = "A"
    doc.events.append(AssEvent(start=1, end=2, text="new, line"))
    expected = (
        "[V4+ Styles]\nFormat: Name, Italic\nStyle: Lead,-1\n; keep\nFormat: Name\nStyle: Other\n"
        "[Events]\nFormat: Name, Producer, Text\nDialogue: 歌手,A,original\n; anchor\n"
        "Format: Text\nDialogue: intact\nFormat: Start, End, Text\nDialogue: 0:00:01.00,0:00:02.00,new, line\n"
    )
    assert serialize_ass(doc, preserve_raw=True) == expected
    again = parse_ass_text(expected)
    assert again.styles == doc.styles
    assert again.events[0] == doc.events[0] and again.events[1] == doc.events[1]
    assert (again.events[2].start, again.events[2].end, again.events[2].text) == (1, 2, "new, line")
    assert serialize_ass(again) == expected


def test_builder_keeps_extension_columns_and_text_last():
    style = AssStyle(name="Singer", extra_fields={"Editor": "声部"})
    event = AssEvent(style="Singer", text="A,B", extra_fields={"Cue-ID": "c1"})
    doc = build_ass_document([style], [event])
    assert doc.style_format == (*ASS_STYLE_FIELDS, "Editor")
    assert doc.event_format == (*ASS_EVENT_FIELDS[:-1], "Cue-ID", "Text")
    again = parse_ass_text(build_ass_text([style], [event]))
    assert again.styles == [style]
    assert again.events[0].extra_fields == event.extra_fields and again.events[0].text == event.text


def test_format_case_change_retains_precision_and_unknown_values():
    doc = parse_ass_text("[V4+ Styles]\nFormat: Name, Fontsize, Code\nStyle: Lead,32.123456,A1\n")
    doc.style_format = ("CODE", "FONTSIZE", "NAME")
    assert serialize_ass(doc) == "[V4+ Styles]\nFormat: CODE, FONTSIZE, NAME\nStyle: A1,32.123456,Lead\n"


def test_constructed_document_gets_missing_sections_and_explicit_formats():
    doc = AssDocument(sections=[AssSection("Original", ["payload"])], script_info={"Title": "Manual"})
    doc.garbage["Video Position"] = "2"
    doc.style_format = ("Name", "Fontsize")
    doc.set_style(AssStyle(name="手动", fontsize=35))
    doc.event_format = ("Text", "Style")
    doc.events.append(AssEvent(text="A,B", style="手动"))
    expected = (
        "[Original]\npayload\n[Script Info]\nTitle: Manual\n[Aegisub Project Garbage]\nVideo Position: 2\n"
        "[V4+ Styles]\nFormat: Name, Fontsize\nStyle: 手动,35\n"
        "[Events]\nFormat: Text, Style\nDialogue: A,B,手动\n"
    )
    assert serialize_ass(doc) == expected
    assert serialize_ass(parse_ass_text(expected), preserve_raw=True) == expected


@pytest.mark.parametrize(("stamp", "seconds"), [
    ("0:00:00.0", 0), ("0:00:00.005", 0.005), ("0:00:00,090", 0.09),
    ("1:02:03.4", 3723.4), ("01:02:03,45", 3723.45), ("100:59:59.999", 363599.999),
])
def test_parse_fractional_time(stamp, seconds):
    assert parse_ass_time(stamp) == seconds


@pytest.mark.parametrize(("seconds", "stamp"), [
    (0, "0:00:00.00"), (0.004, "0:00:00.00"), (0.005, "0:00:00.01"),
    (1.005, "0:00:01.01"), (2.675, "0:00:02.68"), (59.995, "0:01:00.00"),
    (3599.995, "1:00:00.00"), (360000, "100:00:00.00"),
])
def test_centiseconds_round_half_up_with_carry(seconds, stamp):
    assert format_ass_time(seconds) == stamp


@pytest.mark.parametrize("stamp", [
    "-0:00:00.1", "+0:00:00.1", "0:60:00.00", "0:00:60.00", "0:0:01.0", "0:00:1.0",
    "0:00:01", "0:00:01.", "0:00:01.1234", "00:01.00", "0:00:01.5x", "", None,
])
def test_invalid_time_spelling(stamp):
    with pytest.raises(ValueError):
        parse_ass_time(stamp)


@pytest.mark.parametrize("seconds", [-1, float("inf"), float("-inf"), float("nan"), True, "1"])
def test_invalid_time_values(seconds):
    with pytest.raises(ValueError):
        format_ass_time(seconds)


def test_equal_boundaries_mutation_validation_and_stale_timestamp_hints():
    assert AssEvent(start=1, end=1).end == 1
    for arguments in ({"start": -1}, {"start": 2, "end": 1}, {"end": float("nan")}, {"kind": "Other"}):
        with pytest.raises(ValueError):
            AssEvent(**arguments)
    event = AssEvent(start=0.125, end=1, start_raw="0:00:00.001", end_raw="0:00:01,000", text="𠮷")
    assert "0:00:00.13,0:00:01,000,Default" in build_ass_text([AssStyle()], [event])
    doc = build_ass_document([], [event])
    event.end = 0
    with pytest.raises(ValueError):
        serialize_ass(doc)
    with pytest.raises(ValueError):
        parse_ass_text("[Events]\nFormat: Text, End, Start\nDialogue: x,0:00:00.1,0:00:00.2")


@pytest.mark.parametrize(("field", "edited", "start", "end"), [
    ("start", 1.006, "0:00:01.01", "0:00:01.01"),
    ("end", 1.004, "0:00:01.00", "0:00:01.00"),
])
def test_edit_cannot_round_across_the_other_raw_endpoint(field, edited, start, end):
    original = "0:00:01.003,0:00:01.007"
    doc = parse_ass_text("[Events]\nFormat: Start, End, Text\nDialogue: " + original + ",x\n")
    setattr(doc.events[0], field, edited)
    again = parse_ass_text(serialize_ass(doc, preserve_raw=True)).events[0]
    assert (again.start_raw, again.end_raw) == (start, end)
    assert again.start <= again.end


@pytest.mark.parametrize("section_and_row", [
    "[V4+ Styles]\nFormat: Name, Fontsize\nStyle: only",
    "[V4+ Styles]\nFormat: Name, Fontsize\nStyle: name,12,extra",
    "[V4+ Styles]\nFormat: Fontsize, Name\nStyle: nan,Lead",
    "[V4+ Styles]\nFormat: Name, name",
    "[Events]\nFormat: End,,Text",
    "[Events]\nFormat: Start, End, Text\nDialogue: 0:00:00.1,missing",
    "[Events]\nFormat: Start, End\nDialogue: 0:00:00.0,0:00:01.0,extra",
    "[Events]\nFormat: Start, End, Text\nComment: 0:00:00, 3,0:00:01.0,x",
])
def test_malformed_structured_rows_report_the_line(section_and_row):
    with pytest.raises(ValueError, match="第 [23] 行"):
        parse_ass_text(section_and_row)


def test_build_text_as_a_complete_public_entry_point():
    style = AssStyle(name="Lead", fontsize=40.5)
    event = AssEvent(kind="Comment", start=1.005, end=2.25, style="Lead", name="说话人",
                     margin_l=4, margin_r=5, margin_v=6, effect="karaoke", text=LYRIC)
    options = dict(resolution=(1280, 720), title="原曲", wrap_style=2, scaled_border_and_shadow=False,
                   script_info_extra={"YCbCr Matrix": "TV.709", "LyriaIdentityAliases": "A:主唱"})
    text = build_ass_text([style], [event], **options)
    assert text == serialize_ass(build_ass_document([style], [event], **options))
    doc = parse_ass_text(text)
    assert [s.name for s in doc.sections] == ["Script Info", "V4+ Styles", "Events"]
    assert doc.script_info == {
        "Title": "原曲", "ScriptType": "v4.00+", "PlayResX": "1280", "PlayResY": "720",
        "WrapStyle": "2", "ScaledBorderAndShadow": "no", "YCbCr Matrix": "TV.709", "LyriaIdentityAliases": "A:主唱",
    }
    assert doc.get_style("Lead") == style
    assert doc.event_format == ASS_EVENT_FIELDS and doc.style_format == ASS_STYLE_FIELDS
    assert "Format: " + ", ".join(ASS_STYLE_FIELDS) in text
    assert "Format: " + ", ".join(ASS_EVENT_FIELDS) in text
    assert text.endswith("Comment: 0,0:00:01.01,0:00:02.25,Lead,说话人,4,5,6,karaoke," + LYRIC + "\n")
    assert doc.events == [replace(event, start=1.01, start_raw="0:00:01.01", end_raw="0:00:02.25")]
    assert serialize_ass(doc) == text
