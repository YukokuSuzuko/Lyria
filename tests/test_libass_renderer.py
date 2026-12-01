"""Real pixel-level rendering tests for lyricsync.libass_renderer."""
from __future__ import annotations

import pytest

from lyricsync.libass_renderer import LibassRenderer, find_libass_dll


SAMPLE_ASS = """[Script Info]
Title: Libass Real Smoke Test
ScriptType: v4.00+
PlayResX: 640
PlayResY: 360
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Noto Sans CJK JP,34,&H00FFFFFF,&H000000FF,&H00101010,&H80000000,-1,0,0,0,100,100,1,0,1,3,2,2,24,24,24,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:04.00,Default,,0,0,0,,{\\fad(500,500)\\frz8}测试中文字幕と日本語
Dialogue: 1,0:00:05.00,0:00:07.00,Default,,0,0,0,,{\\an7\\pos(40,40)\\p1}m 0 0 l 120 0 120 60 0 60{\\p0}
"""


def test_find_and_load_libass_dll():
    dll = find_libass_dll()
    assert dll.is_file()
    with LibassRenderer(640, 360) as renderer:
        assert renderer.version >= 0x01700000
        assert renderer.dll_path == dll


def test_render_text_fade_vector_and_change_cache():
    with LibassRenderer(640, 360) as renderer:
        assert renderer.set_script(SAMPLE_ASS) is True
        # Identical script does not reparse
        assert renderer.set_script(SAMPLE_ASS) is False

        # Before cue starts -> completely transparent
        f_before = renderer.render(500)
        assert f_before.rgba.shape == (360, 640, 4)
        assert int(f_before.rgba[:, :, 3].max()) == 0
        assert f_before.bitmap_count == 0

        # During fade-in -> partial non-zero alpha
        f_fade = renderer.render(1200)
        assert f_fade.changed is True
        assert f_fade.bitmap_count > 0
        fade_max_alpha = int(f_fade.rgba[:, :, 3].max())
        assert 0 < fade_max_alpha < 255

        # Fully opaque steady period -> higher alpha than during fade-in, and cache hits on identical frame
        f_mid = renderer.render(2500)
        assert f_mid.changed is True
        assert int(f_mid.rgba[:, :, 3].max()) > fade_max_alpha
        # Premultiplied invariant: color channels never exceed alpha
        assert bool((f_mid.rgba[:, :, :3] <= f_mid.rgba[:, :, 3:4]).all())

        f_cached = renderer.render(2550)
        assert f_cached.changed is False
        assert int(f_cached.rgba[:, :, 3].sum()) == int(f_mid.rgba[:, :, 3].sum())

        # Vector drawing (\p1) renders solid pixels inside [40..160, 40..100]
        f_vec = renderer.render(6000)
        assert f_vec.changed is True
        assert f_vec.bitmap_count > 0
        region_alpha = f_vec.rgba[45:95, 45:155, 3]
        assert int(region_alpha.min()) > 200

        # Resize invalidates cache and outputs new dimensions
        renderer.set_frame_size(320, 180)
        f_resized = renderer.render(6000)
        assert f_resized.rgba.shape == (180, 320, 4)
        assert f_resized.changed is True
        assert int(f_resized.rgba[:, :, 3].max()) > 0

        # After all cues end -> transparent again
        f_after = renderer.render(8000)
        assert int(f_after.rgba[:, :, 3].max()) == 0


def test_lifecycle_repeated_open_close_safe():
    for _ in range(30):
        r = LibassRenderer(320, 180)
        r.set_script(SAMPLE_ASS)
        frame = r.render(2500)
        assert int(frame.rgba[:, :, 3].max()) > 0
        r.close()
        r.close()  # idempotent
    with pytest.raises(RuntimeError):
        r.render(0)
