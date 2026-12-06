"""v0.7 karaoke persistence, acoustic adapter, editing and native ASS contracts."""
from copy import deepcopy
import re

import pytest

from lyricsync import karaoke as k
from lyricsync.alignment_tokens import validate_alignment_tokens
from lyricsync.ass_document import build_ass_text, parse_ass_text
from lyricsync.ass_styles import AssStyle
from lyricsync.candidate_tracks import (apply_plan, candidate_project, capture_source, install_candidate,
                                       prepare_apply, read_candidates)
from lyricsync.editing import History, merge_mappings, split_mapping
from lyricsync.local_alignment import candidate_from_alignment
from lyricsync.local_models import NEXTFIRE, QWEN
from lyricsync.model import Mapping, Project
from lyricsync.nextfire_candidate import candidate_from_nextfire
from lyricsync.project_document import ProjectDocument, load_document, write_document


def cue(text, a, b, index=0, *, ruby="", m=(), span=None, kind="lyric"):
    s,e = span if span is not None else (None,None)
    return dict(index=index, text=text, start=a, end=b, ruby=ruby, kind=kind, source_start=s,
                source_end=e, origin="manual", morae=[dict(kana=c,start=x,end=y) for c,x,y in m])


def fake_sudachi(text):
    assert text == "物語"
    return dict(units=[dict(source_start=0,source_end=2,source_text="物語",kana=c,reading=r)
                       for c,r in zip("ものがたり", ("mo","no","ga","ta","ri"))], issues=[])


def test_even_sudachi_groups_preserve_display_and_mora_timing():
    [u] = k.build_even_karaoke_units("物語",1,2,tokenizer=fake_sudachi)
    assert (u["text"],u["ruby"],u["source_start"],u["source_end"],u["origin"]) == ("物語","ものがたり",0,2,"sudachi_even")
    assert [m["kana"] for m in u["morae"]] == list("ものがたり")
    assert [m["start"] for m in u["morae"]] == pytest.approx([1,1.2,1.4,1.6,1.8])
    assert u["morae"][-1]["end"] == 2


def test_fallback_does_not_require_a_working_dictionary_or_drop_punctuation():
    def offline(_):
        raise RuntimeError("no dictionary")
    units = k.build_even_karaoke_units("「星空」 love!",2,3,tokenizer=offline)
    assert "".join(u["text"] for u in units) == "「星空」 love!"
    assert units[0]["start"] == 2 and units[-1]["end"] == 3
    assert all(not u["ruby"] for u in units)
    assert len(units) == 3
    assert k.build_even_karaoke_units("   ",0,1) == []


def test_fallback_respects_european_word_apostrophes_and_accents():
    text = "L’été, don't run!"
    units = k.build_even_karaoke_units(text, 2, 3)
    assert [u["text"] for u in units] == ["L’été, ", "don't ", "run!"]


def test_derived_fx_group_split_never_duplicates_karaoke_on_secondary():
    from lyricsync.layer_groups import sync_group_split
    units = [cue("A",1,2,span=(0,1)), cue("B",2,3,1,span=(1,2))]
    project = Project(mappings=[Mapping(name, [], start=1, end=3, text_override="AB",
                                     karaoke_units=deepcopy(units)) for name in ("main","glow-a")])
    project.settings["cue_ass_effects"] = {"main":{"layer":1}, "glow-a":{"effect":"lyria-glow:main","layer":0}}
    result = sync_group_split(project, "glow-a", split_char_index=1, cut_time=2)
    assert (result["primary_left_id"], len(result["right_ids"])) == ("main", 2)
    assert not next(m for m in project.mappings if m.id == "glow-a").karaoke_units
    assert all(not m.karaoke_units for m in project.mappings
               if m.id in result["right_ids"] and m.id != result["primary_right_id"])


def test_known_chinese_never_uses_japanese_dictionary():
    units = k.karaoke_from_qwen("世界", [dict(text="世界",start_time=0,end_time=1)],
        language="Chinese",tokenizer=lambda _:pytest.fail("Japanese dictionary should not run"))
    assert [r["text"] for r in units] == ["世","界"]
    assert not any(r["ruby"] for r in units)


def test_acoustic_words_restore_original_surface_once_and_retain_word_boundaries():
    text = "Ａ～♪ 君！ 君"
    words = [dict(text=s,start_time=a,end_time=b) for s,a,b in
             (("A",.1,.3),("君",.4,.8),("君",.9,1.1))]
    values = k.karaoke_from_qwen(text, words, offset_seconds=2, tokenizer=lambda _: None)
    assert "".join(u["text"] for u in values) == text
    assert [(u["start"],u["end"]) for u in values] == [(2.1,2.3),(2.4,2.8),(2.9,3.1)]
    assert all(text[u["source_start"]:u["source_end"]] == u["text"] for u in values)
    assert k.karaoke_from_qwen(text,words[:-1]) == []


def test_actual_qwen_candidate_pipeline_refuses_wrong_words_and_preserves_undo(tmp_path):
    old = Mapping("a",[],start=8,end=9,text_override="Go go!")
    doc = ProjectDocument(Project(mappings=[old]))
    snap = capture_source(doc,"vocal")
    source = [dict(id="a",text="Go go!")]
    words = [dict(text="Go",start_time=.4,end_time=.8),dict(text="go",start_time=1.2,end_time=1.4)]
    result = dict(model_id=QWEN.id,revision=QWEN.revision,duration=2,words=words)
    v = candidate_from_alignment(snap, source, result, offset_seconds=1)
    track = v["rows"][0]["karaoke_units"]
    assert [u["kind"] for u in track] == ["lyric","rest","lyric"]
    assert all(u["origin"] == "qwen" for u in track)
    assert [u["start"] for u in track if u["kind"] == "lyric"] == pytest.approx([1.4,2.2])
    assert "".join(u["text"] for u in track) == "Go go!"
    assert candidate_project(v).mappings[0].karaoke_units == track
    before = doc.project.to_dict()
    install_candidate(doc,v)
    assert doc.project.to_dict() == before
    assert read_candidates(doc.source_candidates) == ([v], "")
    path = tmp_path / "qwen-with-karaoke.lyria"
    write_document(doc.snapshot(explicit_save=True), path)
    doc = load_document(path)
    assert doc.source_candidates[0]["rows"][0]["karaoke_units"] == track
    h = History()
    apply_plan(doc,h,prepare_apply(doc,v["id"],["a"]))
    assert doc.project.mappings[0].karaoke_units == track
    restored,_ = h.restore(doc.project,validator=doc.validate_project)
    assert restored.to_dict() == before
    bad = candidate_from_alignment(snap,source, dict(result,words=[dict(words[0],text="wrong"),words[1]]))
    assert not bad["rows"][0].get("karaoke_units") and bad["rows"][0]["start"] is None


def test_actual_nextfire_uses_submitted_morae_and_keeps_valid_roman_evidence():
    text = "星"
    doc = ProjectDocument(Project(mappings=[Mapping("a",[],text_override=text)]))
    rows = [dict(id="a",text=text,reading="hoshi",alignment_units=[
        dict(source_start=0,source_end=1,ownership="morpheme",kana=c,reading=r) for c,r in (("ほ","ho"),("し","shi"))])]
    raw = [[i,a,b,.8] for i,(a,b) in enumerate([(4,7),(7,10),(12,13),(13,15),(15,21)],1)]
    data = dict(rows[0],start_time=.2,end_time=1.05,path_score=.8,model_reading="hoshi",frame_seconds=.05,token_spans=raw)
    result = dict(model_id=NEXTFIRE.id, revision=NEXTFIRE.revision,duration=2.,rows=[data])
    record = candidate_from_nextfire(capture_source(doc,"vocal"),rows,result, offset_seconds=2)
    r = record["rows"][0]
    [u] = r["karaoke_units"]
    assert (u["text"],u["ruby"],u["origin"]) == ("星","ほし","nextfire")
    assert [(m["kana"],m["start"],m["end"]) for m in u["morae"]] == [("ほ",2.2,2.5),("し",2.6,3.05)]
    assert validate_alignment_tokens(r["alignment_tokens"])
    assert "".join(t["label"] for t in r["alignment_tokens"]) == "hoshi"
    bad = [dict(t,source_start=None,source_end=None) for t in r["alignment_tokens"]]
    assert not k.karaoke_from_nextfire(text,bad,rows[0]["alignment_units"])


def test_legacy_project_with_stored_graph_and_projection_defaults_without_mutating_input():
    pre = Project(mappings=[Mapping("m",[],text_override="昔")]).to_dict()
    pre["mappings"][0].pop("karaoke_units")
    pre["alignment_graph"]["cue_specs"][0].pop("karaoke_units")
    backup = deepcopy(pre)
    p = Project.from_dict(pre)
    assert p.mappings[0].karaoke_units == [] and pre == backup
    units = [cue("昔",0,1,span=(0,1))]
    p.mappings[0].karaoke_units = units
    value = p.to_dict()
    assert value["alignment_graph"]["cue_specs"][0]["karaoke_units"] == units
    assert Project.from_dict(value).to_dict() == value


@pytest.mark.parametrize("damage",[
    {"index":True}, {"index":1}, {"start":float("nan")}, {"end":float("inf")}, {"start":-.5},
    {"start":1.}, {"source_end":3}, {"ruby":None}, {"ruby":"not kana"},
    {"morae":[dict(kana="漢",start=.1,end=.2)]}, {"kind":"other"}, {"origin":"vocal"},
    {"unknown":True}, {"text":""}, {"kind":"rest"}, {"morae":[dict(kana="き",start=.5,end=1.2)]},
    {"morae":[dict(kana="き",start=.3,end=.5,extra=1)]}, {"morae":[dict(kana="",start=.1,end=.4)]},
    {"morae":[dict(kana="き",start=.2,end=.6),dict(kana="み",start=.5,end=.9)]},
])
def test_strict_schema_applies_in_mapping_constructor(damage):
    bad = cue("君",0,1) | damage
    with pytest.raises(ValueError):
        Mapping("m",[],karaoke_units=[bad])


def test_validating_rejects_overlaps_and_never_accepts_nonroman_alignment_labels():
    with pytest.raises(ValueError):
        k.validate_karaoke_units([cue("a",0,.8),cue("b",.7,1,1)])
    with pytest.raises(ValueError):
        Mapping("m",[],alignment_tokens=[dict(label="君")],karaoke_units=[cue("君",0,1)])


def test_snap_rest_and_middle_gap_are_distinct_and_input_not_mutated():
    xs = [cue("a",0,.3),cue("b",.35,.6,1),cue("c",.71,1.,2),cue("d",1.18,1.5,3)]
    original = deepcopy(xs)
    out = k.normalize_karaoke_units(xs)
    assert [r["kind"] for r in out] == ["lyric","lyric","lyric","rest","lyric"]
    assert out[0]["end"] == .35 and out[1]["end"] == .6
    assert (out[-2]["start"],out[-2]["end"],out[-2]["text"]) == (1.,1.18,"")
    assert k.normalize_karaoke_units(out) == out and original == xs


def test_energy_tail_only_contracts_on_positive_evidence_and_keeps_line_span():
    unit = [cue("歌",1,2,ruby="うた",m=[("う",1,1.15),("た",1.15,2)])]
    a = k.normalize_karaoke_units(unit,audio_rms=dict(values=[.8]*30+[.001]*70,fps=100,start=1))
    assert .33 < a[0]["end"]-1 < .4 and a[1]["kind"] == "rest"
    assert a[0]["morae"][-1]["end"] == a[1]["start"] and a[-1]["end"] == 2
    for data in [([0]*200,100),([1]*110,100),([1]*200,100)]:
        assert k.normalize_karaoke_units(unit,audio_rms=data) == unit


DUR = re.compile(r"\\(?:kf|ko|k)(\d+)")


def centiseconds(body):
    return sum(map(int,DUR.findall(body)))


@pytest.mark.parametrize("tag",["k","ko","kf"])
def test_many_fractional_syllables_never_accumulate_centisecond_drift(tag):
    base = 123.456
    n = 301
    units = [cue("歌",base+i*.0137,base+(i+1)*.0137,i) for i in range(n)]
    expected = round((units[-1]["end"]-base)*100)
    assert centiseconds(k.render_ass_inline_karaoke(units,tag=tag)) == expected
    assert centiseconds(k.render_ass_aegisub_templater(units,tag=tag)) == expected
    assert centiseconds(k.render_ass_inline_karaoke(units,tag=tag)) != n*round(.0137*100)


def test_all_formats_escape_literal_plain_lyrics_but_keep_generated_ass():
    xs = [cue(r"{\fad(0,0)}"+"\n",0,.321),cue("",.321,.5,1,kind="rest"),cue("風",.5,.8,2)]
    body = k.render_ass_inline_karaoke(xs)
    assert r"{\fad(0,0)}" not in body and r"{\kf32}" in body and r"{\k18}" in body and r"\N" in body
    assert r"{\fad(0,0)}" not in k.render_ass_aegisub_templater(xs)
    with pytest.raises(ValueError):
        k.render_ass_inline_karaoke(xs,tag="pos(1,2)")
    no_newline = [cue(r"{\fad(0,0)}",0,1)]
    main,_ = k.render_ass_dual_furigana_events(no_newline,{},(640,360),line_start=0,line_end=1,margin_v=30)
    assert r"{\fad(0,0)}" not in main.text


def test_aegisub_has_one_surface_and_a_continuation_for_each_measured_mora():
    xs = [cue("物語",1.0,1.6,ruby="ものがたり",m=[
        ("も",1,1.11),("の",1.11,1.2),("が",1.2,1.34),("た",1.34,1.51),("り",1.51,1.6)])]
    assert k.render_ass_aegisub_templater(xs) == r"{\kf60}物語|<ものがたり"
    s = k.render_ass_aegisub_templater(xs,per_mora=True)
    assert s.startswith(r"{\kf11}物語|<も{\kf9}#|<の") and s.count("#|<") == 4 and centiseconds(s) == 60


def test_dual_uses_real_two_ass_events_with_shared_column_centres():
    # Cell widths 40, 60: base/ruby require different padding in each column.
    # For both rows the exact geometric centres in script pixels are 150 and 200.
    xs = [cue("星",1,1.5,ruby="ほし",m=[("ほ",1,1.2),("し",1.2,1.5)]),
          cue("月",1.7,2.,1,ruby="おつき")]
    widths = {"星":40,"月":40,"ほし":20,"おつき":60,"\u00a0":10}
    main,ruby = k.render_ass_dual_furigana_events(xs,dict(font_size=40,ruby_size=20,ruby_gap=4),
        (360,200), line_start=.9,line_end=2.1,margin_v=16,measure_width=lambda s,fs:widths[s])
    assert (main.layer,ruby.layer) == (0,1)
    assert main.text.count(r"\pos(") == ruby.text.count(r"\pos(") == 1
    assert r"\pos(130,144)" in main.text and r"\pos(130,120)" in ruby.text
    assert r"\fscx100}" in main.text and r"\h" in main.text
    assert centiseconds(main.text) == centiseconds(ruby.text) == 120
    assert r"{\kf20}ほ{\kf30}し" in ruby.text and r"{\k20}" in main.text
    assert all((e.start,e.end,e.kind) == (.9,2.1,"Dialogue") for e in (main,ruby))
    script = build_ass_text([AssStyle()], [main,ruby], resolution=(360,200))
    assert [e.text for e in parse_ass_text(script).events] == [main.text,ruby.text]


def test_edits_are_pure_clamped_and_rescale_morae():
    xs = [cue("今日",0,.6,ruby="きょう",m=[("きょ",0,.2),("う",.2,.6)],span=(0,2)),
          cue("も",.6,1.,1,span=(2,3))]
    initial = deepcopy(xs)
    moved = k.move_karaoke_boundary(xs,0,-10,min_unit_duration=.15)
    assert moved[0]["end"] == moved[1]["start"] == .15
    assert moved[0]["morae"][0]["end"] == pytest.approx(.05)
    assert moved[0]["morae"][-1]["end"] == .15
    changed = k.update_unit_ruby(xs,0,"キョウ")
    assert changed[0]["ruby"] == "きょう" and [m["kana"] for m in changed[0]["morae"]] == ["きょ","う"]
    assert xs == initial
    with pytest.raises(ValueError):
        k.move_karaoke_boundary(xs,1,.5)
    with pytest.raises(ValueError):
        k.update_unit_ruby(xs,0,"fake1234")


def test_splitting_and_merging_a_syllable_does_not_duplicate_kanji_or_ruby():
    xs = [cue("物語",1,2,ruby="ものがたり",span=(0,2),m=[
        ("も",1,1.2),("の",1.2,1.4),("が",1.4,1.6),("た",1.6,1.8),("り",1.8,2)])]
    a,b = k.split_karaoke_unit(xs,0,1,new_time=1.4)
    assert (a["source_end"],b["source_start"],a["end"],b["start"]) == (1,1,1.4,1.4)
    assert [r["text"] for r in (a,b)] == ["物","語"]
    [merged] = k.merge_karaoke_units([a,b],0)
    assert (merged["text"],merged["ruby"],merged["source_start"],merged["source_end"]) == ("物語","ものがたり",0,2)
    assert xs[0]["origin"] == "manual" and len(xs) == 1


def test_project_split_merge_and_graph_keep_measured_syllables_in_their_cue():
    xs = [cue("AB",.2,.7,span=(0,2)),cue("C",.7,1.,1,span=(2,3))]
    p = Project(mappings=[Mapping("m",[],start=.2,end=1.,text_override="ABC",text_role="source_import",karaoke_units=xs)])
    a,b = split_mapping(p,"m",1,cut=.4)
    assert [r["text"] for r in a.karaoke_units] == ["A"]
    assert [r["text"] for r in b.karaoke_units] == ["B","C"]
    assert a.karaoke_units[-1]["end"] == b.karaoke_units[0]["start"] == .4
    out = merge_mappings(p,[a.id,b.id])
    assert "".join(r["text"] for r in out.karaoke_units) == "ABC"
    assert [(r["source_start"],r["source_end"]) for r in out.karaoke_units] == [(0,1),(1,2),(2,3)]
    assert Project.from_dict(p.to_dict()).mappings[0].karaoke_units == out.karaoke_units


def test_unrelated_translation_offsets_never_become_evidence_for_original():
    xs = [cue("星",1.,2.,span=(0,1))]
    left,right = k.split_cue_karaoke(xs,1.8,None,source_text=None)
    assert len(left)+len(right) == 1 and left[0]["source_start"] is None
    merged = k.merge_cue_karaoke([(xs,None),(deepcopy(xs),None)],start=1,end=2)
    assert [(u["start"],u["end"]) for u in merged] == [(1.,1.5),(1.5,2.)]
    assert all(u["source_start"] is None for u in merged)
    clipped = k.clip_karaoke_units([cue("君",.9,2.,ruby="きみ",m=[("き",.9,1.2),("み",1.2,2)])],1.25,1.8)
    assert clipped[0]["source_start"] is None and clipped[0]["morae"] == [dict(kana="み",start=1.25,end=1.8)]


def test_native_libass_furigana_centres_and_sweeps_both_rows():
    """No GUI: two standalone Dialogue records, rendered by the actual libass."""
    from lyricsync.ass_document import AssEvent
    from lyricsync.libass_renderer import LibassRenderer, LibassNotAvailableError
    import numpy as np
    try:
        renderer = LibassRenderer(640,240)
    except LibassNotAvailableError:
        pytest.skip("native libass is not installed on this test platform")
    style = AssStyle(name="Default",fontname="Microsoft YaHei",fontsize=40,outline=0,shadow=0,
                     primary_colour="&H0000FF00",secondary_colour="&H000000FF")
    def frame(events,ms):
        renderer.set_script(build_ass_text([style],events,resolution=(640,240)))
        return renderer.render(ms).rgba.copy()
    def ink(events):
        y,x = np.where(frame(events,500)[:,:,3] > 60)
        assert len(x)
        return x.min(),x.max(),y.min(),y.max()
    def right(text,sz):
        return ink([AssEvent(end=2,text=rf"{'{'}\an7\pos(30,30)\fs{sz:g}{'}'}"+text)])[1]
    def measure(text,sz):
        # Advance = offset of the same end glyph after the prefix. Includes
        # the face's real nonbreaking-space advance so proportional fonts work.
        mark = "田"
        return float(right(text+mark,sz)-right(mark,sz))
    try:
        units = [cue("田",.1,1.1,ruby="あああ",m=[("あ",.1,.4),("あ",.4,.8),("あ",.8,1.1)])]
        main,ruby = k.render_ass_dual_furigana_events(units,dict(font_size=40,ruby_size=20,ruby_gap=4),
            (640,240),line_start=0,line_end=1.2,margin_v=18,measure_width=measure)
        a0,a1,ay,_ = ink([main]); b0,b1,_,by = ink([ruby])
        assert by < ay
        assert abs((a0+a1)/2-(b0+b1)/2) <= 3
        for event in (main,ruby):
            before,after = frame([event],10),frame([event],1150)
            start_red = (before[:,:,0] > 150) & (before[:,:,1] < 80) & (before[:,:,3] > 60)
            end_green = (after[:,:,1] > 150) & (after[:,:,0] < 80) & (after[:,:,3] > 60)
            assert np.count_nonzero(start_red & end_green) > 8
    finally:
        renderer.close()
