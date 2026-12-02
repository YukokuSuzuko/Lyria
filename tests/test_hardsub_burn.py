"""Track A tests for hard-subtitle encoding, cancellation and delivery."""
from __future__ import annotations

from copy import deepcopy
import hashlib
from pathlib import Path
import os
import subprocess
import threading

import pytest

from lyricsync import hardsub_burn as burn
from lyricsync.ass_fx_presets import apply_glow_layers
from lyricsync.model import Mapping, Project, Translation
from lyricsync.svg_to_ass import get_svg_presets, svg_to_ass_override


def _project():
    return Project(video={"duration": 1.0, "width": 320, "height": 240, "fps": 25},
                   translations=[Translation("lyric", "Lyria test")],
                   mappings=[Mapping("main", ["lyric"], start=0.1, end=0.9, confirmed=True)])


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(ff, *args, timeout=20):
    return subprocess.run([str(ff), "-hide_banner", "-loglevel", "error", "-nostdin", *map(str, args)],
                          capture_output=True, timeout=timeout, check=True,
                          creationflags=burn._windows_flags())


def test_path_escape_and_command_shape():
    path = r"F:\路径 (test)\O'Brien [x],y;z.ass"
    escaped = burn.escape_ffmpeg_filter_path(path)
    assert escaped == r"F\\:/路径\ (test)/O\\\'Brien\ \[x\]\,y\;z.ass"
    cmd = burn.build_hardsub_ffmpeg_cmd("ffmpeg", video_path="movie 1.mp4", ass_path=path,
                                         output_path="new.mp4.part")
    assert cmd[cmd.index("-i") + 1] == "movie 1.mp4"
    assert cmd[cmd.index("-vf") + 1].startswith("ass=filename=" + escaped)
    assert cmd[-3:] == ["-f", "mp4", "new.mp4.part"]
    assert cmd[cmd.index("-progress") + 1] == "pipe:1"
    assert cmd[cmd.index("-c:a") + 1] == "aac"
    assert cmd[cmd.index("-crf") + 1] == "20"
    mkv = burn.build_hardsub_ffmpeg_cmd("ffmpeg", video_path="a", ass_path="b", output_path="c",
                                         container="mkv", encoder="hevc_qsv", quality="compact")
    assert mkv[-3:] == ["-f", "matroska", "c"]
    assert mkv[mkv.index("-c:a") + 1] == "copy"
    assert mkv[mkv.index("-global_quality") + 1] == "24"
    assert "-movflags" not in mkv


@pytest.mark.parametrize(("line", "expected"), [
    ("out_time_us=500000\n", {"out_time_seconds": 0.5, "percent": 50.0}),
    ("out_time_ms=500000", {"out_time_seconds": 0.5, "percent": 50.0}),
    ("out_time_us=-123", {"out_time_seconds": 0.0, "percent": 0.0}),
    ("fps=27.1", {"fps": 27.1}), ("speed=1.3x", {"speed": 1.3}),
    ("progress=end", {"progress": "end", "percent": 100.0}),
    ("out_time_us=N/A", None), ("fps=NaN", None), ("unknown=12", None),
])
def test_progress_line(line, expected):
    assert burn.parse_ffmpeg_progress_line(line, 1) == expected


def test_discovery_prefers_explicit_then_environment(tmp_path, monkeypatch):
    explicit, env = tmp_path / "a.exe", tmp_path / "b.exe"
    explicit.touch()
    env.touch()
    monkeypatch.setenv("LYRIA_FFMPEG_PATH", str(env))
    assert burn.find_ffmpeg_executable(explicit) == explicit.resolve()
    assert burn.find_ffmpeg_executable(tmp_path / "missing.exe") == env.resolve()


def test_probe_checks_hw_and_cache(tmp_path, monkeypatch):
    ff = tmp_path / "ffmpeg.exe"
    ff.touch()
    calls = []
    def run(path, *args):
        calls.append(args)
        if "-encoders" in args:
            return subprocess.CompletedProcess(args, 0,
                " V....D h264_nvenc   NVIDIA\n V..... h264_amf   AMD\n V..... libx264    CPU\n", "")
        name = args[args.index("-c:v") + 1]
        return subprocess.CompletedProcess(args, int(name.endswith("_nvenc")), "", "No device")
    monkeypatch.setattr(burn, "_probe_run", run)
    result = burn.probe_video_encoders(ff)
    assert result["recommended"] == "h264_amf"
    assert [item["available"] for item in result["encoders"]] == [False, True, False, True]
    assert len(calls) == 3 and all("-frames:v" in call for call in calls[1:])
    result["encoders"].clear()
    assert len(burn.probe_video_encoders(ff)["encoders"]) == 4 and len(calls) == 3
    burn.probe_video_encoders(ff, force_refresh=True)
    assert len(calls) == 6


def test_fallback_and_no_artifacts(tmp_path, monkeypatch):
    source, dest, ff = [tmp_path / name for name in ("source.mp4", "dest.mp4", "ffmpeg.exe")]
    source.write_bytes(b"source")
    dest.write_bytes(b"previous")
    ff.touch()
    monkeypatch.setattr(burn, "probe_video_encoders", lambda *a, **k: {"recommended": "h264_nvenc"})
    calls = []
    def encode(cmd, duration, emit, cancel):
        encoder = cmd[cmd.index("-c:v") + 1]
        calls.append(encoder)
        assert dest.read_bytes() == b"previous"
        assert len(list(tmp_path.glob("*.ass"))) == 1
        Path(cmd[-1]).write_bytes(encoder.encode())
        emit(60.0 if encoder == "h264_nvenc" else 25.0, {"progress": "continue"})
        return int(encoder == "h264_nvenc"), "trial error"
    monkeypatch.setattr(burn, "_encode", encode)
    seen = []
    summary = burn.burn_hardsub_video(_project(), video_path=source, output_path=dest,
                                       ffmpeg_path=ff, progress_callback=lambda p, _: seen.append(p))
    assert calls == ["h264_nvenc", "libx264"]
    assert summary["fallback_used"] and summary["encoder_used"] == "libx264"
    assert not summary["hardware_accelerated"]
    assert dest.read_bytes() == b"libx264" and source.read_bytes() == b"source"
    assert seen == [0, 60, 60, 100]
    assert set(tmp_path.iterdir()) == {source, dest, ff}


def test_failure_and_cancellation_preserve_existing_output(tmp_path, monkeypatch):
    source, dest, ff = [tmp_path / name for name in ("source.mp4", "dest.mp4", "ffmpeg.exe")]
    source.write_bytes(b"source")
    dest.write_bytes(b"previous")
    ff.touch()
    event = threading.Event()
    calls = []
    def encode(cmd, duration, emit, cancel):
        calls.append(cmd[cmd.index("-c:v") + 1])
        Path(cmd[-1]).write_bytes(b"broken file")
        if cancel is not None:
            cancel.set()
        return 1, "unable to encode"
    monkeypatch.setattr(burn, "_encode", encode)
    project = _project()
    with pytest.raises(RuntimeError, match="AAC"):
        burn.burn_hardsub_video(project, video_path=source, output_path=dest, ffmpeg_path=ff,
                                encoder="h264_nvenc", audio_mode="copy")
    with pytest.raises(burn.HardsubCancelledError):
        burn.burn_hardsub_video(project, video_path=source, output_path=dest, ffmpeg_path=ff,
                                encoder="h264_nvenc", cancel_event=event)
    assert calls == ["h264_nvenc", "h264_nvenc"]
    assert dest.read_bytes() == b"previous" and source.read_bytes() == b"source"
    assert set(tmp_path.iterdir()) == {source, dest, ff}


def test_same_file_overwrite_and_existing_part_refused(tmp_path, monkeypatch):
    source, ff = [tmp_path / name for name in ("source.mp4", "ffmpeg.exe")]
    source.write_bytes(b"source")
    ff.touch()
    project = _project()
    def call(output_path, **kwargs):
        return burn.burn_hardsub_video(project, video_path=source, output_path=output_path,
                                        ffmpeg_path=ff, encoder="libx264", **kwargs)
    with pytest.raises(ValueError, match="同一文件"):
        call(source)
    alias = tmp_path / "alias.mp4"
    try:
        os.link(source, alias)
    except PermissionError:
        # Windows AppContainer denies creation; exercise the real samefile
        # protection branch with a simulated hardlink identity instead.
        samefile = Path.samefile
        monkeypatch.setattr(Path, "samefile", lambda a, b: b == alias or samefile(a, b))
    with pytest.raises(ValueError, match="同一文件"):
        call(alias)
    dest = tmp_path / "dest.mp4"
    dest.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        call(dest, overwrite=False)
    partial = tmp_path / "dest.mp4.part"
    try:
        os.link(source, partial)
    except PermissionError:
        partial.write_bytes(b"other export")
    prior_part = partial.read_bytes()
    with pytest.raises(FileExistsError, match="临时输出"):
        call(dest)
    assert dest.read_bytes() == b"existing" and source.read_bytes() == b"source"
    assert partial.read_bytes() == prior_part


@pytest.fixture(scope="module")
def real_ffmpeg():
    try:
        return burn.find_ffmpeg_executable()
    except FileNotFoundError:
        pytest.skip("FFmpeg unavailable; set LYRIA_FFMPEG_PATH to run the encoding tests")


@pytest.mark.parametrize(("family", "priority"), [
    ("h264", burn.HW_ENCODER_PRIORITY_H264), ("hevc", burn.HW_ENCODER_PRIORITY_HEVC),
])
def test_real_encoder_probe(real_ffmpeg, family, priority, record_property):
    result = burn.probe_video_encoders(real_ffmpeg, codec_family=family, force_refresh=True)
    assert [entry["id"] for entry in result["encoders"]] == list(priority)
    assert result["encoders"][-1]["available"]
    assert result["recommended"] == next(effect["id"] for effect in result["encoders"] if effect["available"])
    record_property("actual_encoder_probe", repr(result))


def test_real_decorated_ass_burn_and_unicode_filter_path(real_ffmpeg, tmp_path):
    folder = tmp_path / "测试 O'Brien [画面],(甲);乙"
    folder.mkdir()
    source, dest = folder / "源.mp4", folder / "压制.mp4"
    _run(real_ffmpeg, "-f", "lavfi", "-i", "color=black:s=320x240:r=25:d=1",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", source)
    previous = _sha(source)
    project = _project()
    apply_glow_layers(project, target_ids=["main"], glow_color="#EA42FF")
    preset = next(entry for entry in get_svg_presets() if entry["id"] == "star")
    vector = svg_to_ass_override(preset["svg"], target_x=60, target_y=60, max_width=50, max_height=50,
                                 primary_color="#FFFFFF")
    project.mappings.append(Mapping("svg-star", [], start=0.1, end=0.9,
                                    text_override=vector["ass_text"], confirmed=True))
    project.settings["cue_ass_effects"]["svg-star"] = {"layer": 2, "effect": "lyria-svg:star"}
    snapshot = deepcopy(project)
    progress = []
    result = burn.burn_hardsub_video(project, video_path=source, output_path=dest, ffmpeg_path=real_ffmpeg,
                                      encoder="libx264", overwrite=False,
                                      progress_callback=lambda p, update: progress.append((p, update)))
    assert result["file_bytes"] == dest.stat().st_size > 0 and result["cue_count"] == 3
    assert [p for p, _ in progress] == sorted(p for p, _ in progress)
    assert progress[-1][0] == 100 and progress[-1][1]["progress"] == "end"
    assert project == snapshot and _sha(source) == previous
    assert set(folder.iterdir()) == {source, dest}

    def gray(path, timestamp):
        return _run(real_ffmpeg, "-ss", timestamp, "-i", path, "-frames:v", "1", "-pix_fmt", "gray",
                    "-f", "rawvideo", "-").stdout
    inactive, active, original = gray(dest, "0"), gray(dest, "0.5"), gray(source, "0.5")
    assert len(inactive) == len(active) == len(original) == 320 * 240
    assert inactive == original
    assert max(active[y * 320 + x] for y in range(40, 80) for x in range(40, 80)) > 100
    assert max(active[120 * 320:]) > 100


def test_invalid_duration_does_not_claim_part(tmp_path):
    source, ff = [tmp_path / name for name in ("source.mp4", "ffmpeg.exe")]
    source.touch()
    ff.touch()
    project = _project()
    project.video["duration"] = "bad duration"
    with pytest.raises(ValueError):
        burn.burn_hardsub_video(project, video_path=source, output_path=tmp_path / "out.mp4",
                                ffmpeg_path=ff, include_draft=True, encoder="libx264")
    assert set(tmp_path.iterdir()) == {source, ff}


def test_real_cancellation_stops_ffmpeg_and_keeps_previous_video(real_ffmpeg, tmp_path, monkeypatch):
    source, dest = tmp_path / "src.mp4", tmp_path / "prior.mp4"
    _run(real_ffmpeg, "-f", "lavfi", "-i", "color=black:s=320x240:r=25:d=1",
         "-c:v", "libx264", source)
    dest.write_bytes(b"previous video")
    prior_sha = _sha(source)
    base_cmd = burn.build_hardsub_ffmpeg_cmd
    def realtime(*args, **kwargs):
        cmd = base_cmd(*args, **kwargs)
        cmd.insert(cmd.index("-i"), "-re")
        return cmd
    monkeypatch.setattr(burn, "build_hardsub_ffmpeg_cmd", realtime)
    event = threading.Event()
    seen = []
    subprocesses = []
    start = subprocess.Popen
    def remember(*args, **kwargs):
        process = start(*args, **kwargs)
        subprocesses.append(process)
        return process
    monkeypatch.setattr(burn.subprocess, "Popen", remember)
    def callback(percent, state):
        seen.append(percent)
        if len(seen) >= 2:
            event.set()
    with pytest.raises(burn.HardsubCancelledError):
        burn.burn_hardsub_video(_project(), video_path=source, output_path=dest, ffmpeg_path=real_ffmpeg,
                                encoder="libx264", cancel_event=event, progress_callback=callback)
    assert len(subprocesses) == 1 and subprocesses[0].poll() is not None
    assert seen and seen[-1] < 100
    assert dest.read_bytes() == b"previous video" and _sha(source) == prior_sha
    assert set(tmp_path.iterdir()) == {source, dest}
