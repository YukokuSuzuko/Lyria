"""Track A: group boundaries, shared text safety and full-layer operations."""
from copy import deepcopy
import json

import pytest

from lyricsync.ass_fx_presets import apply_glow_layers
from lyricsync.editing import mapping_text
from lyricsync.export import validate_project
from lyricsync.layer_groups import (
    build_layer_groups, clean_comparable_text, expand_group_cue_ids,
    is_vector_drawing_cue, list_project_layer_groups, sync_group_confirm,
    sync_group_delete, sync_group_speaker_and_style, sync_group_split,
    sync_group_text, sync_group_timing, visible_mappings_when_collapsed,
)
from lyricsync.model import Mapping, Project, Translation


def row(id, text="歌詞", start=1.0, end=3.0, **kwargs):
    return Mapping(id, kwargs.pop("translation_ids", []),
                   start=start, end=end, text_override=text, **kwargs)


def fixture():
    project = Project(
        translations=[Translation("pool", "歌詞")],
        mappings=[
            row("glow-lower", r"{\blur6}歌詞", start=1.001, end=3.002),
            row("main", None, translation_ids=["pool"]),
            row("manual", r"{\frz8}{\bord3}歌詞"),
            row("shared-other", None, start=8, end=9, translation_ids=["pool"]),
        ],
    )
    project.settings["cue_ass_effects"] = {
        "glow-lower": {"effect": "lyria-glow:main", "layer": 0,
                       "prefix_tags": r"{\blur6}", "offset_x": 4.25, "offset_y": -2},
        "main": {"layer": 1},
        "manual": {"effect": "lyria-layer:main", "layer": 4, "prefix_tags": r"{\1a&H30&}"},
    }
    return project


def by_id(project, id):
    return next(row for row in project.mappings if row.id == id)


def test_timed_primary_effect_priority_layers_badge_and_order():
    p = fixture()
    result = build_layer_groups(p)
    g = result[0]
    assert g.group_id == g.primary_id == "main"
    assert g.member_ids == ("glow-lower", "main", "manual")
    assert g.secondary_ids == ("glow-lower", "manual")
    assert g.layers == (0, 1, 4) and g.has_glow and g.badge_text == "发光·3层"
    assert (g.clean_text, g.start, g.end) == ("歌詞", 1, 3)
    assert result[1].badge_text == ""
    stats = list_project_layer_groups(p)
    assert (stats["total_mappings"], stats["visible_when_collapsed"], stats["collapsed_hidden_count"],
            stats["multi_layer_group_count"]) == (4, 2, 2, 1)
    assert stats["groups"] == [g.to_dict()]
    assert len(list_project_layer_groups(p, include_singletons=True)["groups"]) == 2
    assert json.loads(json.dumps(stats)) == stats
    assert [m.id for m in visible_mappings_when_collapsed(p)] == ["main", "shared-other"]
    assert expand_group_cue_ids(p, ["main", "manual", "unknown", "main"]) == [
        "glow-lower", "main", "manual", "unknown"]


def test_plain_layers_independent_ignored_vectors_and_interval_limits():
    p = Project(mappings=[
        row("plain-low", r"{\bord3} A "),
        row("middle", "B"),
        row("plain-high", "A"),
        row("different-end", "A", end=3.01),
        row("ignored", "A", ignored=True),
        row("svg-id", "A"),
        row("effect-vector", "A"),
        row("drawing-tag", r"{\an7\p1}A{\p0}"),
        row("not-drawing", r"{\pbo3}A{\p0}"),
    ])
    p.settings["cue_ass_effects"] = {"plain-high": {"layer": 1}, "effect-vector": {"effect": "lyria-svg:star"}}
    groups = build_layer_groups(p)
    assert groups[0].primary_id == "plain-high"
    assert groups[0].member_ids == ("plain-low", "plain-high", "not-drawing")
    assert groups[0].badge_text == "FX·3层"
    assert [m.id for m in visible_mappings_when_collapsed(p)] == [
        "middle", "plain-high", "different-end", "ignored", "svg-id", "effect-vector", "drawing-tag"]
    assert all(is_vector_drawing_cue(p, by_id(p, id)) for id in ("svg-id", "effect-vector", "drawing-tag"))
    assert not is_vector_drawing_cue(p, by_id(p, "not-drawing"))
    assert clean_comparable_text(r" {\frz10}A{\bord4} B ") == "A B"


def test_untimed_requires_explicit_binding_and_supports_blank_link():
    p = Project(mappings=[
        row("parent", start=None, end=None),
        row("mere-repeat", start=None, end=None),
        row("child", start=None, end=None, lineage_ids=["parent"]),
        row("other-child", start=None, end=None),
        row("timed"),
        row("blank1", "", start=None, end=None),
        row("blank2", r"{\blur6}", start=None, end=None),
        row("blank3", "", start=None, end=None),
    ])
    p.settings["cue_ass_effects"] = {
        "other-child": {"effect": "lyria-layer:parent"},
        "blank2": {"effect": "lyria-glow:blank1"},
    }
    groups = build_layer_groups(p)
    assert [g.member_ids for g in groups] == [
        ("parent", "child", "other-child"), ("mere-repeat",), ("timed",),
        ("blank1", "blank2"), ("blank3",)]


def test_near_neighbors_dont_bridge_outside_tolerance():
    p = Project(mappings=[row("a"), row("b", start=1.0015), row("c", start=1.003)])
    assert [g.member_ids for g in build_layer_groups(p)] == [("a", "b"), ("c",)]


def test_text_preserves_shared_pool_text_role_and_other_layer_metadata():
    p = fixture()
    effects = deepcopy(p.settings["cue_ass_effects"])
    assert sync_group_text(p, "main", r"{\fad(1,2)}替換") == {
        "updated_ids": ["glow-lower", "main", "manual"], "primary_id": "main"}
    assert p.translations[0].text == "歌詞"
    assert mapping_text(p, by_id(p, "shared-other")) == "歌詞"
    assert [(mapping_text(p, m), m.human_edited) for m in p.mappings[:3]] == [
        ("替換", True), (r"{\fad(1,2)}替換", True), (r"{\frz8}{\bord3}替換", True)]
    assert by_id(p, "main").text_role == "translation"
    assert by_id(p, "glow-lower").translation_ids == by_id(p, "glow-lower").lyric_ids == []
    assert p.settings["cue_ass_effects"] == effects


def test_timing_confirmation_speaker_style_and_delete():
    p = fixture()
    ids = ["glow-lower", "main", "manual"]
    assert sync_group_timing(p, "glow-lower", start=2, end=5) == {"updated_ids": ids}
    assert [(m.start, m.end) for m in p.mappings[:3]] == [(2, 5)] * 3
    assert sync_group_confirm(p, ["manual"], True) == {"updated_ids": ids}
    assert all(m.confirmed and m.human_edited for m in p.mappings[:3])
    assert not p.mappings[3].confirmed
    assert sync_group_speaker_and_style(p, ["main"], speaker_id="voice", speaker_name="歌手",
                                        style_id="lead") == {"updated_ids": ids}
    assert [(m.speaker_id, m.speaker_name, m.style_id) for m in p.mappings[:3]] == [("voice","歌手","lead")] * 3
    assert sync_group_timing(p, "main", start=None, end=None, clear=True) == {"updated_ids": ids}
    assert [(m.start, m.end) for m in p.mappings[:3]] == [(None, None)] * 3
    p.settings["manual_locked_ids"] = ["shared-other"]
    assert sync_group_delete(p, ["manual"]) == {"removed_ids": ids}
    assert [m.id for m in p.mappings] == ["shared-other"]
    assert p.settings["cue_ass_effects"] == {}
    assert p.settings["manual_locked_ids"] == ["shared-other"]


def test_split_grapheme_and_right_hand_effect_id_rebinding():
    p = fixture()
    value = "e\u0301👩‍💻終"
    for m in p.mappings[:3]:
        m.text_override = r"{\frz8}" + value if m.id != "glow-lower" else value
    existing = deepcopy(p.settings["cue_ass_effects"])
    result = sync_group_split(p, "glow-lower", split_char_index=1, cut_time=2.25)
    left, right = result["left_ids"], result["right_ids"]
    assert left == ["glow-lower", "main", "manual"]
    assert result["primary_left_id"] == "main"
    assert result["primary_right_id"] == right[1] and right[0].startswith("glow-")
    assert len(set(right) | set(left)) == 6
    for original, twin in zip(left, right):
        a, b = by_id(p, original), by_id(p, twin)
        assert a.end == b.start == 2.25
        assert clean_comparable_text(mapping_text(p, a)) == "e\u0301"
        assert clean_comparable_text(mapping_text(p, b)) == "👩‍💻終"
        assert a.human_edited and b.human_edited
        assert p.settings["cue_ass_effects"][original] == existing[original]
    for source, new in ((left[0], right[0]), (left[2], right[2])):
        expected = dict(existing[source], effect=existing[source]["effect"].split(":")[0] + ":" + right[1])
        assert p.settings["cue_ass_effects"][new] == expected
    rebuilt = build_layer_groups(p)
    assert [g.primary_id for g in rebuilt] == ["main", right[1], "shared-other"]
    assert p.translations[0].text == "歌詞"


@pytest.mark.parametrize("op", [
    lambda p: sync_group_text(p, "main", "修改"),
    lambda p: sync_group_timing(p, "main", start=1, end=5),
    lambda p: sync_group_split(p, "main", split_char_index=1, cut_time=2),
    lambda p: sync_group_delete(p, ["main"]),
    lambda p: sync_group_confirm(p, ["main"], True),
    lambda p: sync_group_speaker_and_style(p, ["main"], style_id="new"),
])
def test_locked_secondary_rejects_whole_operation(op):
    p = fixture()
    p.settings["manual_locked_ids"] = ["manual"]
    before = p.to_dict()
    with pytest.raises(ValueError):
        op(p)
    assert p.to_dict() == before


@pytest.mark.parametrize("op", [
    lambda p: sync_group_timing(p, "main", start=True, end=5),
    lambda p: sync_group_timing(p, "main", start=float("nan"), end=5),
    lambda p: sync_group_timing(p, "main", start=3, end=3),
    lambda p: sync_group_split(p, "main", split_char_index=True, cut_time=2),
    lambda p: sync_group_split(p, "main", split_char_index=2, cut_time=2),
    lambda p: sync_group_split(p, "main", split_char_index=1, cut_time=1.0005),
    lambda p: sync_group_confirm(p, ["main", "missing"], True),
    lambda p: sync_group_speaker_and_style(p, ["main"], style_id=3),
    lambda p: build_layer_groups(p, time_tol=True),
])
def test_invalid_input_is_atomic(op):
    p = fixture()
    before = p.to_dict()
    with pytest.raises(ValueError):
        op(p)
    assert p.to_dict() == before

@pytest.mark.parametrize("timing", [(None, None), (1, 2)])
def test_empty_text_requires_actual_effect_binding_not_lineage(timing):
    start, end = timing
    p = Project(mappings=[
        row("empty", "", start, end),
        row("lineage-only", "", start, end, lineage_ids=["empty"]),
        row("glow-child", r"{\blur2}", start, end, lineage_ids=["empty"]),
    ])
    p.settings["cue_ass_effects"] = {"glow-child": {"effect": "lyria-glow:empty"}}
    assert [g.member_ids for g in build_layer_groups(p)] == [
        ("empty", "glow-child"), ("lineage-only",)]


def test_text_edit_from_glow_keeps_imported_primary_and_other_source_backlinks():
    p = Project(translations=[Translation("t1", "old"), Translation("t2", "old")],
                mappings=[row("main", None, translation_ids=["t1"], confirmed=True),
                          row("ordinary-import", None, translation_ids=["t2"], confirmed=True)])
    glow = apply_glow_layers(p, target_ids=["main"])["created_glow_ids"][0]
    assert validate_project(p, draft=False) == []
    effects = deepcopy(p.settings["cue_ass_effects"])
    assert sync_group_text(p, glow, r"{\i1}new")["primary_id"] == "main"
    assert mapping_text(p, by_id(p, glow)) == r"{\i1}new"
    assert [(by_id(p, mid).translation_ids, mapping_text(p, by_id(p, mid)))
            for mid in ("main", "ordinary-import")] == [(["t1"], "new"), (["t2"], "new")]
    assert by_id(p, glow).translation_ids == []
    assert [item.text for item in p.translations] == ["old", "old"]
    assert p.settings["cue_ass_effects"] == effects
    assert validate_project(p, draft=False) == []


def test_delete_group_retains_provenance_and_reconnects_pending_survivors():
    p = Project(translations=[Translation("a", "first"), Translation("t", "layers"),
                              Translation("b", "last")],
                mappings=[row("a", None, 0, 1, translation_ids=["a"], confirmed=True),
                          row("main", None, 1, 2, translation_ids=["t"], confirmed=True),
                          row("b", None, 2, 3, translation_ids=["b"], confirmed=True)])
    glow = apply_glow_layers(p, target_ids=["main"])["created_glow_ids"][0]
    p.settings["pending_text_splits"] = [{"left": "a", "right": glow},
                                         {"left": glow, "right": "main"},
                                         {"left": "main", "right": "b"}]
    p.settings["manual_locked_ids"] = ["b"]
    assert validate_project(p, draft=False) == []
    assert sync_group_delete(p, [glow])["removed_ids"] == [glow, "main"]
    assert p.settings["manual_locked_ids"] == ["b"] and p.settings["cue_ass_effects"] == {}
    assert p.settings["pending_text_splits"] == [{"left": "a", "right": "b"}]
    assert [m.id for m in p.mappings] == ["a", "b"]
    removed = p.settings["deleted_mappings"]
    assert [(r["id"], r["translation_ids"]) for r in removed] == [(glow, []), ("main", ["t"])]
    assert [e.text for e in p.translations] == ["first", "layers", "last"]
    assert validate_project(p, draft=False) == []
