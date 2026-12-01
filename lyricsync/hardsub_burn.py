"""FFmpeg-backed ASS hard-subtitle export with cancellable atomic delivery."""
from __future__ import annotations

from collections import deque
from collections.abc import Callable
from copy import deepcopy
import math
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any

from .export import missing_time_rows, render_project_ass, validate_project
from .model import Project
from .shared_runtime import application_dir


class HardsubCancelledError(RuntimeError):
    """The caller cancelled the export."""


HW_ENCODER_PRIORITY_H264 = ("h264_nvenc", "h264_amf", "h264_qsv", "libx264")
HW_ENCODER_PRIORITY_HEVC = ("hevc_nvenc", "hevc_amf", "hevc_qsv", "libx265")
QUALITY_PRESETS = ("high", "balanced", "compact")
_FAMILIES = {"h264": HW_ENCODER_PRIORITY_H264, "hevc": HW_ENCODER_PRIORITY_HEVC}
_LEGACY_FFMPEG = Path("F:/Lyria-0.5.2-ASS-FX-20261129/package/v0.5.2-r2/_internal/resources/ffmpeg.exe")
_PROBE_CACHE: dict[tuple[str, str], dict[str, Any]] = {}
_CACHE_LOCK = threading.Lock()


def _windows_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def find_ffmpeg_executable(explicit_path: str | Path | None = None) -> Path:
    here = Path(__file__).resolve().parents[1]
    app = application_dir()
    candidates = [explicit_path, os.environ.get("LYRIA_FFMPEG_PATH")]
    if app:
        candidates += [app / "_internal/resources/ffmpeg.exe", app / "resources/ffmpeg.exe"]
    candidates.append(_LEGACY_FFMPEG)
    for root in (here, here.parent):
        candidates += [root / "_internal/resources/ffmpeg.exe", root / "resources/ffmpeg.exe"]
        package = root / "package"
        if package.is_dir():
            candidates.extend(sorted(package.glob("*/_internal/resources/ffmpeg.exe")))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate).resolve()
    fallback = shutil.which("ffmpeg")
    if fallback:
        return Path(fallback).resolve()
    raise FileNotFoundError("找不到 FFmpeg，可设置 LYRIA_FFMPEG_PATH 指向 ffmpeg.exe。")


def escape_ffmpeg_filter_path(path: str | Path) -> str:
    """Escape both filter-option parsing and the surrounding filtergraph."""
    value = str(path)
    if os.name == "nt" or re.match(r"^[A-Za-z]:\\|^\\\\", value):
        value = value.replace("\\", "/")
    if not value or any(c in value for c in "\0\r\n"):
        raise ValueError("字幕路径为空或含不可用于 FFmpeg 滤镜的字符。")
    def escaped(raw: str, special: str) -> str:
        return "".join("\\" + c if c in special else c for c in raw)
    return escaped(escaped(value, "\\':"), "\\'[],; \t")


def _family(value: str) -> tuple[str, ...]:
    if value not in _FAMILIES:
        raise ValueError("编码格式必须为 h264 或 hevc。")
    return _FAMILIES[value]


def _probe_run(ff: Path, *args: str, timeout: int = 6):
    return subprocess.run([str(ff), *args], stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, creationflags=_windows_flags())


def _reason(message: str, default: str) -> str:
    lines = [line.strip() for line in message.splitlines() if line.strip()]
    return (lines[0] if lines else default)[:400]


def probe_video_encoders(ffmpeg_path: str | Path | None = None, *, codec_family: str = "h264",
                         force_refresh: bool = False) -> dict[str, Any]:
    priority = _family(codec_family)
    ff = find_ffmpeg_executable(ffmpeg_path)
    key = (str(ff), codec_family)
    with _CACHE_LOCK:
        if not force_refresh and key in _PROBE_CACHE:
            return deepcopy(_PROBE_CACHE[key])
    try:
        listing = _probe_run(ff, "-hide_banner", "-encoders")
        if listing.returncode:
            raise RuntimeError(_reason(listing.stderr, "FFmpeg 无法枚举编码器。"))
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("FFmpeg 枚举编码器超时。") from exc
    names = set(re.findall(r"(?m)^\s*V[A-Z.]{5}\s+(\w+)\s", listing.stdout))
    family_name = "H.264" if codec_family == "h264" else "HEVC"
    labels = (f"NVIDIA NVENC ({family_name} 硬件加速)",
              f"AMD AMF ({family_name} 硬件加速)",
              f"Intel QSV ({family_name} 核显硬件加速)", f"CPU 软件编码 ({priority[-1]})")
    encoders = []
    for index, name in enumerate(priority):
        hardware = index < 3
        available = name in names
        reason = "ok" if available else "FFmpeg 未列出该编码器"
        if hardware and available:
            try:
                result = _probe_run(ff, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                                    "color=c=black:s=256x144:d=0.04", "-frames:v", "1",
                                    "-c:v", name, "-f", "null", "-")
                available = result.returncode == 0
                reason = "ok" if available else _reason(result.stderr, "1 帧实测失败")
            except (subprocess.TimeoutExpired, OSError) as exc:
                available = False
                reason = "1 帧实测超时" if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
        encoders.append(dict(id=name, label=labels[index], hardware=hardware,
                             available=available, reason=reason))
    result = dict(ffmpeg_path=str(ff), codec_family=codec_family, encoders=encoders,
                  recommended=next((item["id"] for item in encoders if item["available"]), None))
    with _CACHE_LOCK:
        _PROBE_CACHE[key] = deepcopy(result)
    return result


def _modes(container: str, quality: str, audio_mode: str) -> None:
    if container not in ("mp4", "mkv"):
        raise ValueError("输出容器必须为 mp4 或 mkv。")
    if quality not in QUALITY_PRESETS:
        raise ValueError("画质必须为 high、balanced 或 compact。")
    if audio_mode not in ("auto", "copy", "aac", "none"):
        raise ValueError("音频模式必须为 auto、copy、aac 或 none。")


def _quality_args(encoder: str, quality: str) -> list[str]:
    index = QUALITY_PRESETS.index(quality)
    crf = str((16, 20, 24)[index])
    if encoder.endswith("_nvenc"):
        return ["-rc", "vbr", "-cq", crf, "-b:v", "0", "-preset", ("p5", "p5", "p4")[index]]
    if encoder.endswith("_amf"):
        return ["-rc", "cqp", "-qp_i", crf, "-qp_p", str(int(crf) + 2)]
    if encoder.endswith("_qsv"):
        return ["-global_quality", crf, "-preset", ("medium", "medium", "fast")[index]]
    return ["-crf", crf, "-preset", ("medium", "medium", "fast")[index]]


def build_hardsub_ffmpeg_cmd(ffmpeg_path: str | Path, *, video_path: str | Path,
                              ass_path: str | Path, output_path: str | Path,
                              encoder: str = "libx264", container: str = "mp4",
                              quality: str = "balanced", audio_mode: str = "auto",
                              video_codec_args: list[str] | None = None) -> list[str]:
    _modes(container, quality, audio_mode)
    if not any(encoder in candidates for candidates in _FAMILIES.values()):
        raise ValueError("不支持的视频编码器。")
    audio = ("aac" if container == "mp4" else "copy") if audio_mode == "auto" else audio_mode
    video_filter = (f"ass=filename={escape_ffmpeg_filter_path(ass_path)},"
                    "pad=ceil(iw/2)*2:ceil(ih/2)*2,format=yuv420p")
    args = [str(ffmpeg_path), "-y", "-hide_banner", "-nostdin", "-nostats",
            "-i", str(video_path), "-map", "0:v:0", "-vf", video_filter,
            "-c:v", encoder, *(video_codec_args if video_codec_args is not None
                               else _quality_args(encoder, quality))]
    if audio == "none":
        args += ["-an"]
    else:
        args += ["-map", "0:a?", "-c:a", audio]
        if audio == "aac":
            args += ["-b:a", "256k"]
    if container == "mp4":
        args += ["-movflags", "+faststart"]
    return args + ["-progress", "pipe:1", "-stats_period", "0.25", "-f",
                   "mp4" if container == "mp4" else "matroska", str(output_path)]


def parse_ffmpeg_progress_line(line: str, duration_seconds: float) -> dict[str, Any] | None:
    key, sep, value = line.strip().partition("=")
    if not sep:
        return None
    try:
        if key in ("out_time_us", "out_time_ms"):
            # Both FFmpeg keys historically contain microseconds.
            seconds = max(0.0, int(value) / 1_000_000)
            percent = min(100.0, 100.0 * seconds / duration_seconds) if duration_seconds > 0 else 0.0
            return {"out_time_seconds": seconds, "percent": percent}
        if key in ("fps", "speed"):
            number = float(value.removesuffix("x") if key == "speed" else value)
            return {key: number} if math.isfinite(number) else None
        if key == "progress" and value in ("continue", "end"):
            return {"progress": value, **({"percent": 100.0} if value == "end" else {})}
    except (ValueError, OverflowError):
        return None
    return None


def _cancelled(event: threading.Event | None) -> None:
    if event is not None and event.is_set():
        raise HardsubCancelledError("已取消视频压制导出。")


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        try:
            process.terminate()
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def _encode(cmd: list[str], duration: float, emit: Callable[[float, dict], None],
            cancel_event: threading.Event | None) -> tuple[int, str]:
    _cancelled(cancel_event)
    process = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                               creationflags=_windows_flags())
    with process:
        packets: Queue[str | None] = Queue()
        diagnostics: deque[str] = deque(maxlen=40)
        def read_progress() -> None:
            try:
                for line in process.stdout:
                    packets.put(line)
            finally:
                packets.put(None)

        def read_errors() -> None:
            for line in process.stderr:
                diagnostics.append(line.rstrip()[-2000:])

        readers = [threading.Thread(target=read_progress, daemon=True),
                   threading.Thread(target=read_errors, daemon=True)]
        for reader in readers:
            reader.start()
        current: dict[str, Any] = {}
        last = 0.0
        try:
            while True:
                _cancelled(cancel_event)
                try:
                    line = packets.get(timeout=0.05)
                except Empty:
                    continue
                if line is None:
                    break
                item = parse_ffmpeg_progress_line(line, duration)
                if item is None:
                    continue
                current.update(item)
                if "progress" in item:
                    # Completion is reported only after the final file is installed.
                    last = max(last, min(99.9, current.get("percent", last)))
                    packet = dict(current, percent=last)
                    if packet["progress"] == "end":
                        packet["progress"] = "continue"
                    emit(last, packet)
            while process.poll() is None:
                _cancelled(cancel_event)
                time.sleep(0.05)
            _cancelled(cancel_event)
        finally:
            _stop(process)
            for reader in readers:
                reader.join()
        return process.returncode, "\n".join(diagnostics)


def _aliases(a: Path, b: Path) -> bool:
    if os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve())):
        return True
    try:
        return a.samefile(b)
    except FileNotFoundError:
        return False


def _check_output(source: Path, output: Path, overwrite: bool) -> None:
    if _aliases(source, output):
        raise ValueError("输出视频不能与源视频为同一文件。")
    if os.path.lexists(output) and not overwrite:
        raise FileExistsError(f"输出视频已存在：{output}")


def burn_hardsub_video(
    project: Project, *, video_path: str | Path, output_path: str | Path, frame_index: Any = None,
    container: str = "mp4", encoder: str = "auto", codec_family: str = "h264",
    quality: str = "balanced", audio_mode: str = "auto", include_draft: bool = False,
    skip_missing_times: bool = False, overwrite: bool = True, ffmpeg_path: str | Path | None = None,
    progress_callback: Callable[[float, dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None, content_mode: str | None = None,
) -> dict[str, Any]:
    started = time.monotonic()
    priority = _family(codec_family)
    _modes(container, quality, audio_mode)
    if encoder != "auto" and not any(encoder in values for values in _FAMILIES.values()):
        raise ValueError("不支持的视频编码器。")
    _cancelled(cancel_event)
    source = Path(video_path).resolve()
    if not source.is_file():
        raise FileNotFoundError(f"源视频不存在：{source}")
    # Normalize the containing directory without following a destination link.
    output = Path(output_path).absolute()
    output = output.parent.resolve() / output.name
    _check_output(source, output, overwrite)
    if not output.parent.is_dir():
        raise FileNotFoundError(f"输出目录不存在：{output.parent}")
    duration = float(project.video.get('duration') or 0)
    omissions = missing_time_rows(project) if skip_missing_times else []
    omitted_ids = {row["id"] for row in omissions}
    allowed = {f"{cue_id}：{reason}" for cue_id in omitted_ids
               for reason in ("缺少合法视觉时间", "时间超出视频")}
    problems = [problem for problem in validate_project(project, draft=include_draft) if problem not in allowed]
    if problems:
        raise ValueError(("无法压制草稿硬字幕：" if include_draft else "无法正式压制硬字幕：") + "；".join(problems))
    ass_text = render_project_ass(project, frame_index=frame_index, omitted_ids=omitted_ids, content_mode=content_mode)
    ff = find_ffmpeg_executable(ffmpeg_path)
    if encoder == "auto":
        selected = probe_video_encoders(ff, codec_family=codec_family)["recommended"]
        if not selected:
            raise RuntimeError("没有可用的视频编码器。")
    else:
        selected = encoder
    _cancelled(cancel_event)
    part = output.with_name(output.name + ".part")
    # Exclusive creation prevents following a symlink/hardlink or destroying
    # a different export's partial file when FFmpeg opens this pathname.
    try:
        fd = os.open(part, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise FileExistsError(f"临时输出已存在，不会覆盖：{part}") from exc
    os.close(fd)
    ass: Path | None = None
    fallback = False
    percent = 0.0
    def emit(value: float, state: dict) -> None:
        nonlocal percent
        percent = max(value, percent)
        if progress_callback is not None:
            progress_callback(percent, dict(state, percent=percent, encoder=selected))
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="\n",
                                         suffix=".ass", prefix=".lyria-hardsub-", dir=output.parent,
                                         delete=False) as stream:
            ass = Path(stream.name)
            stream.write(ass_text)
        emit(0.0, {"progress": "continue"})
        while True:
            command = build_hardsub_ffmpeg_cmd(ff, video_path=source, ass_path=ass,
                                               output_path=part, encoder=selected, container=container,
                                               quality=quality, audio_mode=audio_mode)
            status, error = _encode(command, duration, emit, cancel_event)
            _cancelled(cancel_event)
            if status == 0 and part.stat().st_size > 0:
                break
            if encoder == "auto" and selected in priority[:3] and not fallback:
                selected = priority[-1]
                fallback = True
                continue
            detail = _reason(error, f"FFmpeg 退出码 {status}，未生成有效视频。")
            if container == "mp4" and audio_mode == "copy":
                detail += "；MP4 可能不支持源音轨，建议选择 AAC、自动或 MKV。"
            raise RuntimeError("硬字幕视频压制失败：" + detail)
        file_bytes = part.stat().st_size
        _cancelled(cancel_event)
        _check_output(source, output, overwrite)
        if overwrite:
            os.replace(part, output)
        elif os.name == "nt":
            os.rename(part, output)  # Windows rename never overwrites.
        else:
            os.link(part, output)  # POSIX no-clobber publication.
        emit(100.0, {"progress": "end"})
        return dict(ok=True, output_path=str(output), encoder_used=selected,
                    hardware_accelerated=selected not in ("libx264", "libx265"),
                    fallback_used=fallback, container=container, quality=quality, file_bytes=file_bytes,
                    elapsed_seconds=time.monotonic() - started,
                    cue_count=sum(line.startswith("Dialogue:") for line in ass_text.splitlines()))
    finally:
        try:
            if ass is not None:
                ass.unlink(missing_ok=True)
        finally:
            part.unlink(missing_ok=True)
