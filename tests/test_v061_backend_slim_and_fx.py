"""v0.6.1 Track A contracts. No network; all writable fixtures are in tmp_path."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import re
import socket
import sys
from zipfile import ZipFile

import pytest

from lyricsync import ass_fx_presets as fx
from lyricsync import export, layer_groups as groups, local_models as lm, svg_to_ass as svg
from lyricsync.model import Mapping, Project, Translation


ROOT = Path(__file__).resolve().parents[1]
ICON = r"{\p1\1c&H52D4FF&\3c&H007EE6&}m 0 0 l 4 8 8 0{\p0\r}"
GRADIENTS = {
    "grad_sakura_lilac": ("#FF9EC4", "#B58CFF", "char_1c"),
    "grad_sky_cloud": ("#58C4FF", "#FFFFFF", "char_1c"),
    "grad_ocean_amethyst": ("#3FD2FF", "#8F6BFF", "char_1c"),
    "grad_mint_breeze": ("#6EF3C5", "#4CA8FF", "char_1c"),
    "grad_sunrise_amber": ("#FFE082", "#FF7E8A", "char_1c"),
    "grad_champagne_gold": ("#FFF7DC", "#FFB938", "char_1c"),
    "grad_cyber_magenta": ("#00E5FF", "#FF3E9D", "char_1c"),
    "grad_crimson_twilight": ("#FF5263", "#7C4DFF", "char_1c"),
    "grad_neon_outline": ("#B58CFF", "#56D4FF", "char_3c"),
    "grad_time_flash": ("#FFFFFF", "#C5A8FF", "time"),
}
GLOWS = {
    "glow_moonlit_lilac": (10, 0, "#B58CFF", 0, 0),
    "glow_neon_drop": (9, 0, "#67C6FF", 3, 4),
    "glow_warm_gold": (11, 1.5, "#FFC96B", 0, 1),
}


def by_id(project, cue_id):
    return next(m for m in project.mappings if m.id == cue_id)


def cue(cue_id, text, start=1, end=3):
    return Mapping(cue_id, [], text_override=text, text_role="source_import",
                   start=start, end=end, confirmed=True)


def test_exact_gradient_and_solid_glow_catalog():
    gradients = {row["id"]: row for row in fx.get_fx_presets("grad")}
    assert gradients.keys() == GRADIENTS.keys()
    for key, (first, last, mode) in GRADIENTS.items():
        row = gradients[key]
        assert row["name"] and row["badge"] and row["description"]
        assert re.search(r"[\u3400-\u9fff]", row["name"])
        params = row["params"]
        assert (params["start_color"], params["end_color"], params["grad_mode"]) == (first, last, mode)
    flash = gradients["grad_time_flash"]["params"]
    assert (flash["t1_ms"], flash["t2_ms"]) == (0, 550)
    glow = {row["id"]: row["params"] for row in fx.get_fx_presets("glow")}
    for key, expected in GLOWS.items():
        params = glow[key]
        assert tuple(params[k] for k in ("blur", "bord", "glow_color", "offset_x", "offset_y")) == expected
        assert (params["top_color"], params["strip_top_outline"], params["glow_alpha"]) == ("#FFFFFF", True, 0)


def test_glow_solid_fill_at_zero_border_and_independent_explicit_channels():
    default = fx.build_glow_prefix_tags()
    for tag in (r"\blur10", r"\bord0", r"\1c&HFF8CB5&", r"\3c&HFF8CB5&",
                r"\1a&H00&", r"\3a&H00&", r"\shad0"):
        assert tag in default
    assert r"\1a&HFF&" not in default
    custom = fx.build_glow_prefix_tags(blur=3.5, bord=0, primary_color="#123456",
                                     glow_color="#ABCDEF", primary_alpha=17, glow_alpha=72,
                                     extra_tags=r"{\fad(10,20)}")
    for tag in (r"\blur3.5", r"\1c&H563412&", r"\3c&HEFCDAB&",
                r"\1a&H11&", r"\3a&H48&", r"\fad(10,20)", r"\shad0"):
        assert tag in custom


def test_plain_top_color_outline_control_and_reapplying_to_child():
    project = Project(translations=[Translation("t", "夜空")], mappings=[
        Mapping("line", ["t"], start=1, end=2, confirmed=True)])
    project.settings["cue_ass_effects"] = {"line": {"prefix_tags": r"{\fad(5,6)\bord3\shad2}"}}
    first = fx.apply_glow_layers(project, target_ids=["line"], top_color="#FFE082", offset_x=3, offset_y=4)
    [base_id] = first["created_glow_ids"]
    effects = project.settings["cue_ass_effects"]
    assert (effects["line"]["layer"], effects[base_id]["layer"]) == (1, 0)
    top = effects["line"]["prefix_tags"]
    assert all(tag in top for tag in (r"\bord0", r"\shad0", r"\1c&H82E0FF&", r"\fad(5,6)"))
    assert r"\bord3" not in top and r"\shad2" not in top
    assert effects[base_id]["effect"] == "lyria-glow:line"
    assert (effects[base_id]["offset_x"], effects[base_id]["offset_y"]) == (3, 4)
    base = by_id(project, base_id)
    assert (base.text_override, base.translation_ids, base.lyric_ids) == ("夜空", [], [])
    result = fx.apply_glow_layers(project, target_ids=[base_id, "line"], glow_color="#123456")
    assert result == {"created_glow_ids": [], "updated_glow_ids": [base_id], "parent_ids": ["line"]}
    assert len(project.mappings) == 2 and r"\1c&H563412&" in project.settings["cue_ass_effects"][base_id]["prefix_tags"]

    keep = Project(mappings=[cue("plain", "保持")])
    keep.settings["cue_ass_effects"] = {"plain": {"prefix_tags": r"{\bord4\shad2}"}}
    fx.apply_glow_layers(keep, target_ids=["plain"], strip_top_outline=False)
    assert all(tag in keep.settings["cue_ass_effects"]["plain"]["prefix_tags"] for tag in (r"\bord4", r"\shad2"))


def test_reapplying_from_an_old_third_layer_still_updates_the_actual_root():
    p = Project(mappings=[cue("parent", "歌詞")])
    [base_id] = fx.apply_glow_layers(p, target_ids=["parent"])["created_glow_ids"]
    p.mappings.append(cue("glow-obsolete", "歌詞"))
    p.settings["cue_ass_effects"]["glow-obsolete"] = {"effect": "lyria-glow:" + base_id}
    result = fx.apply_glow_layers(p, target_ids=["glow-obsolete"], glow_color="#004488")
    assert result == {"parent_ids": ["parent"], "created_glow_ids": [], "updated_glow_ids": [base_id]}
    assert r"\1c&H884400&" in p.settings["cue_ass_effects"][base_id]["prefix_tags"]
    assert all(m.id in ("parent", base_id, "glow-obsolete") for m in p.mappings)


def test_gradient_top_retains_its_character_colors_but_glow_geometry_is_monochrome():
    plain = "夜" + ICON + "空"
    gradient = fx.build_char_gradient_text(plain, "#FF0000", "#0000FF")
    p = Project(mappings=[cue("lyric", gradient)])
    [gid] = fx.apply_glow_layers(p, target_ids=["lyric"], top_color="#FFE082")["created_glow_ids"]
    top = p.settings["cue_ass_effects"]["lyric"]["prefix_tags"]
    assert r"\1c&H82E0FF&" not in top and r"\bord0" in top and r"\shad0" in top
    assert by_id(p, "lyric").text_override == gradient
    base = by_id(p, gid).text_override
    assert r"\p1" in base and r"\p0" in base and "m 0 0 l 4 8 8 0" in base
    assert {value.upper() for value in re.findall(r"\\(?:1c|c|3c)\s*&H([0-9a-f]+)&", base, re.I)} <= {"FF8CB5"}
    assert export.strip_ass_tags_and_drawings(base, inline_placeholder="□") == "夜□空"
    assert by_id(p, gid).translation_ids == by_id(p, gid).lyric_ids == []


@pytest.mark.parametrize(("target", "expected"), [
    (None, r"{\fad(1,2)}甲乙"), ("1c", r"{\fad(1,2)\3c&H332211&}甲乙"),
    ("3c", r"{\c&H123456&\fad(1,2)}甲{\1c&H010203&}乙"),
])
def test_strip_only_requested_colors_preserving_mixed_blocks_and_inline_vector(target, expected):
    source = r"{\c&H123456&\fad(1,2)\3c&H332211&}甲{\1c&H010203&}乙" + ICON
    assert fx.strip_char_gradient_tags(source, target=target) == expected + ICON


@pytest.mark.parametrize("target", ["1c", "3c"])
def test_switching_five_gradients_never_accumulates_or_recolors_drawing(target):
    # Four visible graphemes; not extra stops for the combining accent, lyric newline or draw coordinates.
    text = r"{\fad(10,20)}" + "夜e\u0301" + ICON + r"\N" + "空☀️"
    gradient = text
    palettes = list(GRADIENTS.values())[:5]
    for start, end, _mode in palettes:
        gradient = fx.build_char_gradient_text(gradient, start, end, target=target)
        single_pass = fx.build_char_gradient_text(text, start, end, target=target)
        assert gradient == single_pass
        assert ICON in gradient and gradient.replace(ICON, "").count("\\" + target + "&H") == 4
        assert fx.strip_char_gradient_tags(gradient, target=target) == text


@pytest.mark.parametrize(("font_size", "scale", "height", "pbo"), [(48, .92, 44.16, -6), (4, .1, 8, -1)])
def test_inline_svg_normalizes_bounds_not_viewbox_and_resets_lyric_style(font_size, scale, height, pbo):
    source = '<svg viewBox="0 0 200 200"><rect x="-12" y="30" width="20" height="40"/></svg>'
    item = svg.svg_to_inline_ass(source, font_size=font_size, scale_em=scale,
                                primary_color="#FFD452", outline_color="#E67E00")
    assert item["shape_count"] == 1 and item["scaled_size"] == pytest.approx([height / 2, height])
    draw = item["drawing"]
    coords = [float(v) for v in re.findall(r"-?(?:\d+(?:\.\d*)?|\.\d+)", draw)]
    assert (min(coords[::2]), min(coords[1::2]), max(coords[::2]), max(coords[1::2])) == pytest.approx(
        (0, 0, height / 2, height), abs=.05)
    inline = item["ass_inline"]
    assert inline.endswith(r"{\p0\r}") and draw in inline
    for tag in (r"\p1", r"\pbo" + str(pbo), r"\1c&H52D4FF&", r"\3c&H007EE6&", r"\bord1.5", r"\shad0"):
        assert tag in inline
    assert not re.search(r"\\(?:pos|an\d|blur)", inline)


def test_gold_star_shape_and_explicit_baseline():
    star = svg.BUILTIN_SVG_PRESETS["gold_star"]
    assert (star["default_color"], star["outline_color"]) == ("#FFD452", "#E67E00")
    assert svg.svg_path_to_ass_drawing("M50 4 L63 35 L97 38 L71 60 L79 93 L50 75 L21 93 L29 60 L3 38 L37 35 Z") == (
        svg.svg_path_to_ass_drawing(re.search(r'\bd=["\']([^"\']+)', star["svg"])[1]))
    item = svg.svg_to_inline_ass(star["svg"], baseline_offset=4, blur=2.5, bord=0)
    assert item["shape_count"] == 1 and r"\pbo4" in item["ass_inline"] and r"\blur2.5" in item["ass_inline"]


@pytest.mark.parametrize(("source", "expected"), [
    (ICON, ""), (r"{\p9}m 1 2 l 3 4", ""), ("歌词" + ICON, "歌词[星]"),
    (ICON + "歌" + ICON, "[星]歌[星]"), ("歌" + r"{\p2}m 1 2 l 3 4", "歌[星]"),
    (r"{\pbo4\bord1}词", "词"), (r"  {\b1}两 个  ", "两 个"),
])
def test_plain_measurement_excludes_vector_coordinates(source, expected):
    assert export.strip_ass_tags_and_drawings(source, inline_placeholder="[星]") == expected


def test_tag_and_drawing_measurement_does_not_hide_real_overflow():
    # Roughly 14 wide glyphs fit on a line here. Raw override blocks alone must not consume space.
    long_icon = r"{\p1\1c&HFFFFFF&}" + "m 0 0 " + "l 12 15 " * 100 + r"{\p0\r}"
    gradient = fx.build_char_gradient_text("天空舞台", "#FF0000", "#FFFFFF") + long_icon
    samples = ["天空舞台□", gradient, long_icon, "长" * 250]
    rows = export.layout_entries([(i, i + .75, text) for i, text in enumerate(samples)],
                                 resolution=(320, 180), font_size=20)
    assert [row["overflow"] for row in rows] == [False, False, False, True]
    assert rows[1]["text"] == gradient and rows[2]["text"] == long_icon


def test_equal_visible_lyrics_with_inline_icons_group_without_absorbing_vector_or_plain_row():
    upper = r"{\1c&H0000FF&}甲" + ICON + "乙"
    lower = r"{\blur7}甲" + ICON.replace("52D4FF", "FFFFFF") + "乙"
    p = Project(mappings=[cue("upper", upper), cue("lower", lower),
                          cue("svg-star", ICON), cue("unrelated", "甲乙")])
    p.settings["cue_ass_effects"] = {"upper": {"layer": 1},
                                      "lower": {"layer": 0, "effect": "lyria-glow:upper"},
                                      "svg-star": {"effect": "lyria-svg:gold_star", "layer": 2}}
    assert groups.clean_comparable_text(upper) == groups.clean_comparable_text(lower) == "甲\ufffc乙"
    assert not groups.is_vector_drawing_cue(p, by_id(p, "upper"))
    assert groups.is_vector_drawing_cue(p, by_id(p, "svg-star"))
    assert {frozenset(g.member_ids) for g in groups.build_layer_groups(p)} == {
        frozenset(("upper", "lower")), frozenset(("svg-star",)), frozenset(("unrelated",))}


POS = re.compile(r"\\pos\s*\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)")


def positions(text):
    return {tuple(map(float, pair)) for pair in POS.findall(text)}


def positions_project():
    p = Project(mappings=[cue("line", r"{\pos(100,50)}歌" + ICON),
                          cue("other", "同帧不同句"), cue("svg-star", r"{\pos(40,30)}" + ICON)],
                video={"width": 640, "height": 360, "duration": 10})
    p.settings.update(subtitle_position="custom", subtitle_horizontal_percent=45, subtitle_height_percent=75)
    p.settings["cue_ass_effects"] = {
        "line": {"layer": 1},
        "svg-star": {"effect": "lyria-svg:gold_star", "layer": 3, "prefix_tags": r"{\bord2}"},
    }
    [glow] = fx.apply_glow_layers(p, target_ids=["line"], offset_x=3, offset_y=-4)["created_glow_ids"]
    # An existing authored prefix should be measured with its offset, not with the layout default.
    effects = p.settings["cue_ass_effects"]
    effects[glow]["prefix_tags"] = fx.merge_override_tags(effects[glow]["prefix_tags"], {"pos": r"\pos(100,50)"})
    return p, glow


def test_effective_rows_use_raw_positions_or_project_anchor_plus_per_cue_offset():
    p, glow = positions_project()
    rows = {r["cue_id"]: r for r in export.project_layout_rows(p)}
    expected = {"line": (100, 50, 1, False, False), glow: (103, 46, 0, False, True),
                "svg-star": (40, 30, 3, True, False), "other": (288, 270, 0, False, False)}
    for key, values in expected.items():
        assert tuple(rows[key][field] for field in
                     ("effective_x", "effective_y", "layer", "is_vector", "is_glow")) == values
    assert (rows[glow]["effect"], rows["svg-star"]["effect"]) == ("lyria-glow:line", "lyria-svg:gold_star")


def test_per_group_drag_reaches_disk_export_once_without_moving_neighbors(tmp_path):
    p, glow = positions_project()
    original_globals = {k: deepcopy(v) for k, v in p.settings.items() if k != "cue_ass_effects"}
    before = deepcopy(by_id(p, "other"))
    drag = groups.sync_group_position(p, glow, x=123.24, y=77.84)
    assert (drag["x"], drag["y"]) == pytest.approx((123.2, 77.8))
    assert set(drag["updated_ids"]) == {"line", glow}
    assert positions(by_id(p, "line").text_override) == {(123.2, 77.8)}
    effects = p.settings["cue_ass_effects"]
    for mapped_id in ("line", glow):
        assert positions(effects[mapped_id]["prefix_tags"]) == {(123.2, 77.8)}
    assert (effects[glow]["offset_x"], effects[glow]["offset_y"]) == (3, -4)
    assert positions(by_id(p, "svg-star").text_override) == {(40, 30)}
    standalone = groups.sync_group_position(p, "svg-star", x=200, y=120)
    assert standalone["updated_ids"] == ["svg-star"]
    assert positions(by_id(p, "svg-star").text_override) == {(200, 120)}
    assert by_id(p, "other") == before
    assert {k: v for k, v in p.settings.items() if k != "cue_ass_effects"} == original_globals

    rows = {row["cue_id"]: row for row in export.project_layout_rows(p)}
    assert (rows[glow]["effective_x"], rows[glow]["effective_y"]) == pytest.approx((126.2, 73.8))
    output = tmp_path / "moved.ass"
    export.export_project(p, output)
    for ass in (export.render_project_ass(p), output.read_text(encoding="utf-8-sig")):
        # Each ASS event is tested independently: parsing the ten fields preserves commas inside override tags.
        events = [line.removeprefix("Dialogue: ").split(",", 9) for line in ass.splitlines()
                  if line.startswith("Dialogue: ")]
        assert len(events) == 4
        expected = {("0", "lyria-glow:line"): (126.2, 73.8), ("1", ""): (123.2, 77.8),
                    ("3", "lyria-svg:gold_star"): (200, 120), ("0", ""): (288, 270)}
        actual = {(fields[0], fields[8]): positions(fields[9]) for fields in events}
        assert actual == {key: {xy} for key, xy in expected.items()}


@pytest.mark.parametrize(("x", "y"), [(float("nan"), 10), (10, float("inf")), ("12", 20), (10, True)])
def test_invalid_drag_is_atomic(x, y):
    p, glow = positions_project()
    before = deepcopy(p)
    with pytest.raises(ValueError):
        groups.sync_group_position(p, glow, x=x, y=y)
    assert p == before and list(p.mappings) == list(before.mappings)


def test_finite_offscreen_drag_clamps_to_desktop_canvas_margin():
    p, glow = positions_project()
    result = groups.sync_group_position(p, "line", x=1e200, y=-1e200)
    assert (result["x"], result["y"]) == (p.video["width"] + 200, -200)
    assert positions(p.settings["cue_ass_effects"][glow]["prefix_tags"]) == {(840, -200)}
    assert positions(by_id(p, "line").text_override) == {(840, -200)}


def test_native_libass_draws_colored_lyric_on_both_sides_of_star_and_half_open_glow():
    # Compare real libass pixels, not just override strings. The inline helper must still end
    # in a reset; when used on L1 the cue's selected top color must resume after the icon.
    from lyricsync.libass_renderer import LibassRenderer

    star = svg.BUILTIN_SVG_PRESETS["gold_star"]
    inline = svg.svg_to_inline_ass(star["svg"], font_size=36, primary_color=star["default_color"],
                                  outline_color=star["outline_color"])["ass_inline"]
    p = Project(mappings=[cue("lyric", "M" + inline + "M")],
                video={"width": 480, "height": 270})
    p.settings.update(font_size=36, subtitle_position="bottom")
    [gid] = fx.apply_glow_layers(p, target_ids=["lyric"], top_color="#30E0C0",
                                 glow_color="#355CFF", blur=4, bord=0)["created_glow_ids"]
    with LibassRenderer(480, 270) as renderer:
        renderer.set_script(export.render_project_ass(p))
        assert not renderer.render(950).rgba[:, :, 3].any()
        frame = renderer.render(1500).rgba.astype("int16")
        r, g, b, a = (frame[:, :, i] for i in range(4))
        gold = (r > g + 15) & (g > b + 50) & (a > 160)
        teal = (g > r + 70) & (b > r + 50) & (a > 160)
        gold_x = gold.nonzero()[1]
        teal_x = teal.nonzero()[1]
        assert gold_x.size > 10 and teal_x.size > 10
        assert (teal_x < gold_x.min()).any() and (teal_x > gold_x.max()).any()
        assert not renderer.render(3000).rgba[:, :, 3].any()

        # With the top omitted, the lower layer must still draw a soft, colored fill
        # at bord0 both before and after the star. Render only L0 without editing the project.
        renderer.set_script(export.render_project_ass(p, omitted_ids=["lyric"]))
        base = renderer.render(1500).rgba.astype("int16")
        r, g, b, a = (base[:, :, i] for i in range(4))
        blue_x = ((b > r + 10) & (b > g + 10) & (a > 15)).nonzero()[1]
        assert blue_x.size > 10
        assert (blue_x < gold_x.min()).any() and (blue_x > gold_x.max()).any()
        assert by_id(p, gid).start == 1

        # Explicit per-letter ink wins over any restored default top paint.
        line = by_id(p, "lyric")
        line.text_override = fx.build_char_gradient_text("M" + inline + "M", "#FF2020", "#2020FF")
        fx.apply_glow_layers(p, target_ids=[gid], top_color="#30E0C0")
        renderer.set_script(export.render_project_ass(p, omitted_ids=[gid]))
        ink = renderer.render(1500).rgba.astype("int16")
        r, g, b, a = (ink[:, :, i] for i in range(4))
        red_x = ((r > g + 80) & (r > b + 80) & (a > 160)).nonzero()[1]
        blue_x = ((b > g + 80) & (b > r + 80) & (a > 160)).nonzero()[1]
        assert (red_x < gold_x.min()).any() and (blue_x > gold_x.max()).any()


# Pinned identities copied from the handoff, not generated from the artifacts being tested.
V4 = {
    "ch_PP-OCRv4_det_infer.onnx": (4745517, "d2a7720d45a54257208b1e13e36a8479894cb74155a5efe29462512d42f49da9"),
    "ch_PP-OCRv4_rec_infer.onnx": (10857958, "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b"),
    "ch_ppocr_mobile_v2.0_cls_infer.onnx": (585532, "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c"),
    "japan_PP-OCRv4_rec_infer.onnx": (9753335, "e1075a67dba758ecfc7ebc78a10ae61c95ac8fb66a9c86fab5541e33f085cb7a"),
}
V6 = {
    "PP-OCRv6_det_small.onnx": (9929594, "090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f"),
    "PP-OCRv6_rec_medium.onnx": (76629984, "eef444829dbbe18d7fea59a3f6eb75647518d2b3a9568d27c92e42940204894b"),
}
MODEL_IDS = {"ppocr-v4", "ppocr-v6", "tesseract-ocr-win64"}
ARCHIVES = {"ppocr-v4": "lyria-ppocr-v4.zip", "ppocr-v6": "lyria-ppocr-v6.zip",
            "tesseract-ocr-win64": "lyria-tesseract-win64.zip"}


def test_optional_catalog_adds_pins_without_replacing_existing_engines():
    assert MODEL_IDS | {lm.UVR.id, lm.UVR_HQ1.id, lm.QWEN.id, lm.ASR.id, lm.NEXTFIRE.id} <= lm.CATALOG.keys()
    for model_id, required in (("ppocr-v4", V4), ("ppocr-v6", V6)):
        spec = lm.CATALOG[model_id]
        pins = {f.name: (f.size, f.sha256) for f in spec.files}
        assert required.items() <= pins.items()
        for item in spec.files:
            candidates = lm.download_urls(spec, item, "mirror")
            assert candidates and all(u.startswith("https://") and "/main/" not in u for u in candidates)
            assert all("/master/" not in u for u in candidates)
    spec = lm.CATALOG["tesseract-ocr-win64"]
    pins = {f.name: f.sha256 for f in spec.files}
    assert pins["tesseract.exe"] == "c66f0f12ed76f6aa455dac97684bbc86756d6a732380bee09122454cfda3f420"
    for lang, prefix in (("chi_sim", "a5fcb6f0"), ("eng", "7d4322bd"),
                         ("jpn", "1f5de923"), ("jpn_vert", "bf1e2640")):
        assert pins[f"tessdata/{lang}.traineddata"].startswith(prefix)
    assert any(name.lower().endswith(".dll") for name in pins)
    assert not any(name.lower().endswith((".html", ".jar")) for name in pins)


@pytest.fixture
def offline(monkeypatch):
    def unexpected(*_args, **_kwargs):
        pytest.fail("offline OCR operation tried to use the network")
    monkeypatch.setattr(socket, "create_connection", unexpected)
    monkeypatch.setattr(socket.socket, "connect", unexpected)
    monkeypatch.setattr(lm.urllib.request, "urlopen", unexpected)
    monkeypatch.setattr(lm.urllib.request, "build_opener", unexpected)
    for name in ("LYRIA_OCR_MODELS_DIR", "LYRIA_SPLIT_MODEL_CACHE", "LYRICSYNC_TESSERACT",
                 "LYRIA_TESSERACT_DIR", "LYRIA_TESSERACT_ARCHIVE_URL", "TESSDATA_PREFIX"):
        monkeypatch.delenv(name, raising=False)
    return unexpected


def tiny_pinned(monkeypatch, model_id):
    # Keep real component-relative names and pins independent of archive-provided metadata.
    spec = lm.CATALOG[model_id]
    payloads = {item.name: b"fixture:" + item.name.encode("utf-8") for item in spec.files}
    small = replace(spec, files=tuple(lm.ModelFile(name, len(data), sha256(data).hexdigest())
                                      for name, data in payloads.items()))
    monkeypatch.setitem(lm.CATALOG, model_id, small)
    return small, payloads


def zip_payloads(path, payloads):
    with ZipFile(path, "w") as archive:
        for name, content in payloads.items():
            archive.writestr(name, content)
    return path


@pytest.mark.parametrize("fault", ["short", "same-size", "missing", "unsafe-member"])
def test_invalid_zip_never_installs_unverified_files(tmp_path, monkeypatch, offline, fault):
    model_id = "ppocr-v4"
    spec, payloads = tiny_pinned(monkeypatch, model_id)
    name = spec.files[0].name
    if fault == "short":
        payloads[name] = payloads[name][:-1]
    elif fault == "same-size":
        payloads[name] = b"X" * len(payloads[name])
    elif fault == "missing":
        del payloads[name]
    else:
        # A harmless empty directory entry, not a model or executable.
        payloads["../rejected/"] = b""
    archive = zip_payloads(tmp_path / "candidate.zip", payloads)
    manager = lm.ModelManager(tmp_path / "cache")
    with pytest.raises(lm.ModelError):
        manager.import_folder(archive, model_id)
    assert not manager.path(model_id).exists() and not list(tmp_path.rglob("rejected"))
    assert not list(manager.root.glob("*.lock"))
    assert archive.is_file()


def test_manifest_in_untrusted_zip_cannot_repin_same_size_corruption(tmp_path, monkeypatch, offline):
    model_id = "ppocr-v6"
    spec, payloads = tiny_pinned(monkeypatch, model_id)
    name = spec.files[0].name
    payloads[name] = b"!" * len(payloads[name])
    payloads["manifest.json"] = json.dumps({
        "files": [{"path": key, "size": len(data), "sha256": sha256(data).hexdigest()}
                  for key, data in payloads.items()]
    }).encode("utf-8")
    archive = zip_payloads(tmp_path / "untrusted-manifest.zip", payloads)
    manager = lm.ModelManager(tmp_path / "cache")
    with pytest.raises(lm.ModelError):
        manager.import_folder(archive, model_id)
    assert not manager.path(model_id).exists()


@pytest.mark.parametrize("engine,model", [("rapidocr", "ppocrv4"), ("rapidocr", "ppocrv6"),
                                        ("tesseract", "ppocrv4")])
def test_frozen_ocr_missing_fails_before_network_worker_or_engine(tmp_path, monkeypatch, offline, engine, model):
    from lyricsync import vision
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    monkeypatch.setenv("LYRIA_SPLIT_MODEL_CACHE", str(tmp_path / "empty-cache"))
    monkeypatch.setattr("subprocess.Popen", lambda *_a, **_k: pytest.fail("missing OCR launched a child"))
    status = lm.ocr_runtime_status(cache_root=tmp_path / "empty-cache")
    assert all(status[key] is False for key in ("rapidocr_v4_ready", "rapidocr_v6_ready", "tesseract_ready", "any_ocr_ready"))
    assert isinstance(status["models_dir"], str) and isinstance(status["tesseract_dir"], str)
    # Also call the direct providers: neither their init nor the frozen worker factory
    # may even import an OCR engine before verifying that its optional files exist.
    import builtins
    original_import = builtins.__import__

    def checked_import(name, *args, **kwargs):
        if name.split(".")[0] in {"pytesseract", "rapidocr"}:
            pytest.fail("missing optional OCR files still triggered an engine import: " + name)
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", checked_import)
    provider = vision.RapidOCRProvider if engine == "rapidocr" else vision.TesseractOCR
    with pytest.raises(RuntimeError, match="模型下载与加速中心"):
        provider(language="eng", model=model)
    with pytest.raises(RuntimeError, match="模型下载与加速中心"):
        vision.make_ocr({"engine": engine, "ocr_model": model, "language": "eng"})
    assert not (tmp_path / "empty-cache").exists()


def test_development_fallback_and_opt_in_model_dir_take_priority(tmp_path, monkeypatch, offline):
    # Dev resources stay in source; on a clean frozen installation they must not be discovered there.
    cache = tmp_path / "cache"
    assert lm.resolve_ocr_models_dir(cache_root=cache).resolve() == (ROOT / "resources" / "models").resolve()
    assert lm.resolve_tesseract_dir(cache_root=cache).resolve() == (ROOT / "resources" / "tesseract").resolve()
    models = tmp_path / "chosen-directory"
    models.mkdir()
    _, payloads = tiny_pinned(monkeypatch, "ppocr-v4")
    for name, data in payloads.items():
        (models / name).write_bytes(data)
    monkeypatch.setenv("LYRIA_OCR_MODELS_DIR", str(models))
    assert lm.resolve_ocr_models_dir(cache_root=cache).resolve() == models.resolve()


def test_optional_payload_policy_keeps_required_multimedia_runtime():
    from tools import audit_portable_runtime as audit
    manifest = audit.manifest()
    assert set(manifest["optional_downloadable_resources"]) == MODEL_IDS
    required = set(manifest["required_resources"])
    assert {"resources/ffmpeg.exe", "resources/fonts/NotoSansCJKjp-Regular.otf",
            "resources/libass/libass-9.dll"} <= required
    assert {"pyav_codec", "qt_ffmpeg_codec", "opencv_extension"} <= manifest["native_artifacts"].keys()
    assert "opencv_ffmpeg_videoio" not in manifest["native_artifacts"]
    assert audit.is_optional_ocr_payload(r"_internal\RapidOCR\models\duplicate.onnx")
    assert not audit.is_optional_ocr_payload("_internal/rapidocr/models/ppocr_keys_v1.txt")
    assert not any(s.startswith(("resources/models/", "resources/tesseract/")) for s in required)
    for name in ("resources/models/ch_PP-OCRv4_det_infer.onnx", "resources/tesseract/tesseract.exe",
                 "resources/tesseract/tessdata/eng.traineddata"):
        assert audit.is_excluded_copied_file(name)
    for name in ("resources/ffmpeg.exe", "resources/fonts/NotoSansCJKjp-Regular.otf",
                 "resources/libass/libass-9.dll", "av.libs/avcodec-62.dll", "PySide6/avcodec-61.dll",
                 "cv2/opencv_videoio_ffmpeg4100_64.dll"):
        assert not audit.is_excluded_copied_file(name)


def digest_file(path):
    with path.open("rb") as stream:
        from hashlib import file_digest
        return file_digest(stream, "sha256").hexdigest()


def test_real_resource_pack_hash_readback_and_offline_cache_coexistence(tmp_path, monkeypatch, offline):
    # Read-only real assets: all ZIP outputs, unpacked models and receipts stay in pytest's tmp_path.
    from tools.pack_ocr_bundles import pack_ocr_bundles
    out = tmp_path / "bundles"
    result = pack_ocr_bundles(ROOT / "resources", out)
    assert json.loads((out / "manifest.json").read_text(encoding="utf-8-sig")) == result
    bundles = {row["id"]: row for row in result["bundles"]}
    assert bundles.keys() == MODEL_IDS
    cache = tmp_path / "user-models"
    manager = lm.ModelManager(cache)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "slim"), raising=False)
    for model_id in ("ppocr-v6", "ppocr-v4", "tesseract-ocr-win64"):
        entry = bundles[model_id]
        assert entry["filename"] == ARCHIVES[model_id]
        archive = out / entry["filename"]
        assert entry["size"] == archive.stat().st_size and entry["sha256"] == digest_file(archive)
        listing = {item["path"]: (item["size"], item["sha256"]) for item in entry["files"]}
        pins = {f.name: (f.size, f.sha256) for f in lm.CATALOG[model_id].files}
        assert listing == pins
        with ZipFile(archive) as zipped:
            assert len(zipped.infolist()) == len(listing)
            assert {f.filename: f.file_size for f in zipped.infolist()} == {k: v[0] for k, v in listing.items()}
        imported = manager.import_folder(archive, model_id)
        assert imported == manager.verify(model_id)
    # Verifying again after all three are present catches a sibling bundle dropping files during publication.
    for model_id in MODEL_IDS:
        assert manager.verify(model_id).is_dir()
    status = lm.ocr_runtime_status(cache_root=cache)
    assert all(status[name] is True for name in ("rapidocr_v4_ready", "rapidocr_v6_ready", "tesseract_ready", "any_ocr_ready"))
    assert Path(status["models_dir"]) == lm.resolve_ocr_models_dir(cache_root=cache) == cache / "ocr-models"
    assert Path(status["tesseract_dir"]) == lm.resolve_tesseract_dir(cache_root=cache) == cache / "tesseract"

    # Same-size corruption of a private temp file invalidates only its owning component.
    target = cache / "ocr-models" / "japan_PP-OCRv4_rec_infer.onnx"
    with target.open("r+b") as stream:
        first = stream.read(1)
        stream.seek(0)
        stream.write(bytes([first[0] ^ 1]))
    with pytest.raises(lm.ModelError):
        manager.verify("ppocr-v4")
    changed = lm.ocr_runtime_status(cache_root=cache)
    assert changed["rapidocr_v4_ready"] is False
    assert changed["rapidocr_v6_ready"] and changed["tesseract_ready"] and changed["any_ocr_ready"]


@pytest.mark.parametrize("model_id", ["ppocr-v4", "ppocr-v6", "tesseract-ocr-win64"])
def test_explicit_ocr_download_uses_only_mock_transport_and_verifies_results(tmp_path, monkeypatch, offline, model_id):
    from io import BytesIO
    spec, payloads = tiny_pinned(monkeypatch, model_id)
    by_url = {}
    if model_id == "tesseract-ocr-win64":
        user_url = "https://huggingface.co/datasets/example/test/resolve/1234567890/model.zip"
        by_url[user_url] = zip_payloads(tmp_path / "user-selected.zip", payloads).read_bytes()
        options = {"archive_url": user_url}
    else:
        for f in spec.files:
            for url in lm.download_urls(spec, f, "mirror"):
                by_url[url] = payloads[f.name]
        options = {"source": "mirror"}
    calls = []

    class Reply(BytesIO):
        status = 200

        def __init__(self, raw, url):
            super().__init__(raw)
            self.url = url
            self.headers = {"Content-Length": str(len(raw))}

        def geturl(self):
            return self.url

        def getcode(self):
            return self.status

    class FakeOpener:
        def open(self, request, timeout):
            url = request.full_url
            calls.append(url)
            return Reply(by_url[url], url)

    manager = lm.ModelManager(tmp_path / "cache")
    assert manager.download(model_id, opener=FakeOpener(), **options) == manager.verify(model_id)
    assert calls
    for name, payload in payloads.items():
        assert (manager.path(model_id) / name).read_bytes() == payload
