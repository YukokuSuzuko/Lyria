"""Layer layout and timing invariants across preview and ASS export."""
import pytest

from lyricsync import ass_fx_presets as fx, export
from lyricsync.model import Mapping, Project


@pytest.mark.parametrize('count', [2, 3])
def test_stacked_underlays_follow_their_lyric_slot_and_keep_offsets(count):
    p = Project(mappings=[Mapping('main', [], start=2., end=4., text_override='甲乙')])
    p.settings.update(simultaneous_lines=count, karaoke_lead_in_seconds=1.5)
    fx.apply_glow_layers(p, target_ids=['main'])
    fx.apply_glow_layers(p, target_ids=['main'], stack=True, offset_y=4)
    rows = export.project_layout_rows(p)
    assert [r['is_glow'] for r in rows] == [True, True, False]
    assert rows[-1]['display_start'] == .5
    assert [r.get('display_start', r['start']) for r in rows] == [.5, .5, .5]
    assert [r['effective_y'] - rows[-1]['effective_y'] for r in rows] == [0, 4, 0]
    lines = [l for l in export.render_project_ass(p).splitlines() if l.startswith('Dialogue:')]
    assert len(lines) == 3 and all(l.split(',')[1] == '0:00:00.50' for l in lines)
    assert lines[0].split(r'\pos(')[1].split(')')[0] == lines[2].split(r'\pos(')[1].split(')')[0]
