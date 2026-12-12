"""Track A contracts for ASS effects and deterministic SVG drawings."""

from copy import deepcopy
from math import isclose

import pytest

from lyricsync import ass_fx_presets as fx
from lyricsync import svg_to_ass as svg
from lyricsync.model import Mapping, Project


def test_fx_catalog_is_complete_and_independent():
    assert fx.GLOW_EFFECT_PREFIX == "lyria-glow"
    assert fx.FX_CATEGORIES == ("glow", "grad", "fad", "trans", "clip", "svg")
    full = fx.get_fx_presets()
    assert len({item["id"] for item in full}) == len(full)
    for category in fx.FX_CATEGORIES[:5]:
        items = fx.get_fx_presets(category)
        assert len(items) >= 3
        assert all(item["category"] == category for item in items)
        assert all({"id", "category", "name", "badge", "description", "params"} <= item.keys() for item in items)
    full[0]["params"]["changed"] = 1
    assert "changed" not in fx.get_fx_presets()[0]["params"]
    with pytest.raises(ValueError):
        fx.get_fx_presets("not-a-category")


def test_merge_preserves_nested_tags_and_unknown_tags():
    source = r"{\blur3\t(0,400,\blur9\clip(0,0,10,10))\frz10\fnSome Font}"
    assert fx.merge_override_tags(source, {"blur": "4", "frz": None, "bord": "2"}) == (
        r"{\blur4\t(0,400,\blur9\clip(0,0,10,10))\fnSome Font\bord2}"
    )
    assert fx.merge_override_tags(r"\blur3\frz10", {"blur": "", "frz": None}) == ""


def test_glow_tags_channel_alpha_and_extras():
    tags = fx.build_glow_prefix_tags(glow_color="#123456", glow_alpha=64, extra_tags=r"{\frz8}")
    for part in (r"\blur10", r"\bord0", r"\shad0", r"\1c&H563412&", r"\3c&H563412&", r"\1a&H00&", r"\3a&H40&", r"\frz8"):
        assert part in tags
    compat = fx.build_glow_prefix_tags(blur=6, bord=5, glow_color="#123456", glow_alpha=64, primary_alpha=255)
    for part in (r"\blur6", r"\bord5", r"\1a&HFF&"):
        assert part in compat
    assert fx.is_glow_effect("lyria-glow:one")
    assert fx.glow_parent_id("lyria-glow:one") == "one"
    assert fx.glow_parent_id("other") == ""


def test_glow_apply_resync_from_child_and_clear():
    parent = Mapping(
        id="main", start=1, end=2, translation_ids=[], text_override=r"{\frz9}歌詞",
        style_id="named", speaker_id="voice", speaker_name="歌手", style_overrides={"bold": True},
        speaker_style={"font": "Arial"},
    )
    project = Project(mappings=[parent])
    effects = project.settings.setdefault("cue_ass_effects", {})
    effects["main"] = {"prefix_tags": r"{\fad(10,20)}", "layer": 0}
    first = fx.apply_glow_layers(project, target_ids=["main"], offset_x=-3.125, offset_y=8)
    [child_id] = first["created_glow_ids"]
    assert first["parent_ids"] == ["main"] and not first["updated_glow_ids"]
    child = project.mappings[0]
    assert [row.id for row in project.mappings] == [child_id, "main"]
    assert (child.start, child.end, child.text_override) == (1, 2, "歌詞")
    assert (child.style_id, child.speaker_id, child.speaker_name) == ("named", "voice", "歌手")
    assert child.speaker_style == parent.speaker_style and child.speaker_style is not parent.speaker_style
    assert child.style_overrides == parent.style_overrides and child.style_overrides is not parent.style_overrides
    assert child.translation_ids == child.lyric_ids == []
    effects = project.settings["cue_ass_effects"]
    assert effects["main"]["layer"] == 1
    assert effects["main"]["prefix_tags"] == r"{\fad(10,20)\bord0\shad0}"
    assert effects[child_id]["effect"] == "lyria-glow:main"
    assert effects[child_id]["offset_x"] == round(-3.125, 2)
    assert effects[child_id]["offset_y"] == 8
    parent.start, parent.end, parent.text_override = 2, 4, "更新"
    second = fx.apply_glow_layers(project, target_ids=[child_id, "main"], scope="cue_ids")
    assert second == {"created_glow_ids": [], "updated_glow_ids": [child_id], "parent_ids": ["main"]}
    assert project.mappings[0] is child
    assert (child.start, child.end, child.text_override) == (2, 4, "更新")
    project.settings["manual_locked_ids"] = [child_id, "main"]
    assert fx.clear_glow_layers(project, target_ids=[child_id], scope="cue_ids") == {"removed_ids": [child_id]}
    assert [row.id for row in project.mappings] == ["main"]
    assert child_id not in project.settings["cue_ass_effects"]
    assert project.settings["manual_locked_ids"] == ["main"]
    assert project.settings["cue_ass_effects"]["main"]["prefix_tags"] == r"{\fad(10,20)}"
    assert project.settings["cue_ass_effects"]["main"]["layer"] == 0


@pytest.mark.parametrize("options", [{"scope": "bad"}, {"blur": -1}, {"bord": 101},
    {"glow_alpha": 256}, {"offset_x": 4000.1}, {"offset_y": float("nan")}])
def test_glow_invalid_parameters_do_not_mutate(options):
    project = Project(mappings=[Mapping("main", [], start=1, end=2, text_override="lyric")])
    original = deepcopy(project)
    with pytest.raises(ValueError):
        fx.apply_glow_layers(project, target_ids=["main"], **options)
    assert project == original


def test_glows_all_exclude_ignored_and_untimed_empty_rows_and_never_stack():
    project = Project(mappings=[
        Mapping("visible", [], text_override="字"), Mapping("timed", [], start=1, end=2),
        Mapping("ignored", [], start=2, end=3, ignored=True, text_override="ignore"),
        Mapping("empty", []),
    ])
    first = fx.apply_glow_layers(project, scope="all")
    assert first["parent_ids"] == ["visible", "timed"]
    assert len(first["created_glow_ids"]) == 2
    second = fx.apply_glow_layers(project, scope="all")
    assert second["created_glow_ids"] == [] and len(second["updated_glow_ids"]) == 2
    assert set(fx.clear_glow_layers(project)["removed_ids"]) == set(first["created_glow_ids"])
    assert project.settings["cue_ass_effects"] == {}


def test_grapheme_and_time_gradient_and_bands():
    source = "{\\b1}e\u0301" + r"\N" + "👩‍💻" + r"\h" + "終"
    actual = fx.build_char_gradient_text(source, "#000000", "#FFFFFF", target="3c")
    assert actual.startswith(r"{\b1}") and actual.count(r"\3c&") >= 3
    assert "e\u0301" in actual and "👩‍💻" in actual and r"\N" in actual and r"\h" in actual
    assert r"\3c&H000000&" in actual and r"\3c&HFFFFFF&" in actual
    assert fx.build_time_gradient_tag("#123456", "#112233", t1_ms=20, t2_ms=600) == (
        r"{\1c&H563412&\t(20,600,\1c&H332211&)}"
    )
    bands = fx.build_vertical_clip_bands(0, 20, "#000000", "#FFFFFF", bands=2, x_right=40)
    assert [entry["clip"] for entry in bands] == [(0, 0, 40, 10), (0, 10, 40, 20)]
    assert [entry["band_index"] for entry in bands] == [0, 1]
    assert [entry["layer_offset"] for entry in bands] == [0, 1]
    assert [entry["color"] for entry in bands] == ["#000000", "#FFFFFF"]


def test_fade_transform_and_clipping_roundtrip():
    assert fx.build_fad_tag() == r"{\fad(200,200)}"
    assert fx.parse_fad_tag(r"{\t(0,100,\fad(7,8))\fad(21,42)}") == (21, 42)
    assert fx.parse_fad_tag(r"{\frz10}") is None
    assert fx.build_fade_complex_tag(255, 0, 255, 0, 5, 17, 26) == r"{\fade(255,0,255,0,5,17,26)}"
    transform = dict(move=(5, 12.5, -3, 4, 10, 90), org=(1, 2), frx=8.25, fry=5, frz=-10,
                     fax=-0.25, fay=1, fscx=100, fscy=125, an=8)
    assert fx.parse_transform_tags(fx.build_transform_tags(**transform)) == transform
    assert fx.parse_transform_tags(fx.build_transform_tags(pos=(1.5, 2))) == {"pos": (1.5, 2)}
    clip = fx.build_clip_tag(10, 15, -2, 2, inverse=True, animate_to=(4, 8, 0, 1), t1_ms=50, t2_ms=100)
    assert r"\t(50,100," in clip
    assert fx.parse_clip_tag(clip) == {"x1": -2, "y1": 2, "x2": 10, "y2": 15, "inverse": True}
    assert fx.parse_clip_tag(r"{\clip(m 0 0 l 10 10)}") is None


@pytest.mark.parametrize(("path", "drawing"), [
    ("M 0 0 H 20 v 10 h -20 z", "m 0 0 l 20 0 l 20 10 l 0 10 l 0 0"),
    ("M1,2 4,5 7,8", "m 1 2 l 4 5 l 7 8"),
    ("M0 0 Q3 3 6 0 T12 0", "m 0 0 b 2 2 4 2 6 0 b 8 -2 10 -2 12 0"),
    ("m0 0 c0 3 3 3 3 0 s3 -3 3 0", "m 0 0 b 0 3 3 3 3 0 b 3 -3 6 -3 6 0"),
    ("M0 0 l10 0 z m20 0 l5 0", "m 0 0 l 10 0 l 0 0 m 20 0 l 25 0"),
])
def test_svg_path_control_points_and_subpaths(path, drawing):
    assert svg.svg_path_to_ass_drawing(path) == drawing


def test_svg_arc_uses_cubics_and_reaches_endpoint():
    drawing = svg.svg_path_to_ass_drawing("M0 0 a10 10 0 0 1 20 0")
    assert drawing.split().count("b") == 2 and drawing.endswith("20 0")


def test_svg_path_exponents_and_coordinate_transform():
    assert svg.svg_path_to_ass_drawing("M1e1-2 L.5.25", scale=2, translate_x=1, translate_y=3) == "m 21 -1 l 2 3.5"


def test_svg_presets_and_shapes():
    required = {"star", "heart", "ribbon_plate", "sparkle", "music_note", "rounded_badge"}
    assert required <= svg.BUILTIN_SVG_PRESETS.keys()
    for item in svg.get_svg_presets():
        assert {"id", "name", "description", "svg", "default_color"} <= item.keys()
        converted = svg.svg_to_ass_override(item["svg"], primary_color=item["default_color"])
        assert converted["shape_count"] >= 1
        assert converted["ass_text"].startswith(converted["prefix_tags"])
        assert converted["ass_text"].endswith(r"{\p0}")
    xml = (
        '<svg xmlns="http://www.w3.org/2000/svg"><g transform="translate(10,20) scale(2)">'
        '<rect x="0" y="0" width="10" height="20"/><circle cx="5" cy="5" r="2"/>'
        '<ellipse cx="5" cy="5" rx="2" ry="3"/><polygon points="1,1 2,1 2,2"/>'
        '<polyline points="1,2 3,4 5,5"/><path d="M 0 0 L 2 3"/></g></svg>'
    )
    result = svg.svg_to_ass_override(xml, target_x=100, target_y=50, max_width=80, max_height=40,
                                     primary_color="#123456", outline_color="#89ABCD", bord=2, blur=3)
    assert result["bounds"] == pytest.approx([10, 20, 30, 60])
    assert result["scaled_size"] == [20, 40] and result["shape_count"] == 6
    for tag in (r"\an7", r"\pos(90,30)", r"\1c&H563412&", r"\3c&HCDAB89&", r"\bord2", r"\blur3", r"\p1"):
        assert tag in result["prefix_tags"]


def test_svg_uses_curve_extrema_not_control_polygon():
    result = svg.svg_to_ass_override("M0 0 C0 40 40 40 40 0", max_width=80, max_height=80)
    assert result["bounds"] == pytest.approx([0, 0, 40, 30])
    assert isclose(result["scaled_size"][0], 80) and isclose(result["scaled_size"][1], 60)


@pytest.mark.parametrize("path", ["", "M", "L0 0", "M1 2 A3 4 0 2 0 5 6", "M1 2 L3", "M1 2 ¥", "M1e999 2 L3 4"])
def test_invalid_paths_raise_value_error(path):
    with pytest.raises(ValueError):
        svg.svg_path_to_ass_drawing(path)


@pytest.mark.parametrize("content", [
    "<svg><path></svg>",
    "<svg><script>not executable</script></svg>",
    '<!DOCTYPE svg SYSTEM "local-test.dtd"><svg><path d="M0 0L1 1"/></svg>',
    "<svg/>",
])
def test_svg_malformed_or_non_drawable_xml_is_rejected(content):
    with pytest.raises(ValueError):
        svg.svg_to_ass_override(content)


def test_glow_and_fade_transform_clip_nest_both_orders_backend():
    from lyricsync import export

    parent = Mapping(
        id="main",
        start=1.0,
        end=4.0,
        translation_ids=[],
        text_override="测试光晕淡入嵌套",
    )
    project = Project(mappings=[parent], video={"width": 1280, "height": 720, "duration": 8.0})
    project.settings["cue_ass_effects"] = {
        "main": {
            "prefix_tags": r"{\fad(200,200)\frz-8\clip(100,200,800,900)}",
            "layer": 0,
        }
    }

    first = fx.apply_glow_layers(project, target_ids=["main"], blur=10.0, offset_x=2.0, offset_y=3.0)
    [glow_id] = first["created_glow_ids"]
    # Adjust blur slider afterwards and verify mirrored fade/transform/clip stay intact.
    second = fx.apply_glow_layers(project, target_ids=["main"], blur=16.0, offset_x=2.0, offset_y=3.0)
    assert second["updated_glow_ids"] == [glow_id]

    effects = project.settings["cue_ass_effects"]
    glow_prefix = effects[glow_id]["prefix_tags"]
    assert r"\fad(200,200)" in glow_prefix
    assert r"\frz-8" in glow_prefix
    assert r"\clip(100,200,800,900)" in glow_prefix

    ass_text = export.render_project_ass(project)
    dialogue_lines = [line for line in ass_text.splitlines() if line.startswith("Dialogue:")]
    assert len(dialogue_lines) == 2
    for dlg in dialogue_lines:
        assert r"\fad(200,200)" in dlg
        assert r"\frz-8" in dlg
        assert r"\clip(100,200,800,900)" in dlg

    fx.clear_glow_layers(project, target_ids=["main"], scope="cue_ids")
    assert project.settings["cue_ass_effects"]["main"]["prefix_tags"] == r"{\fad(200,200)\frz-8\clip(100,200,800,900)}"
