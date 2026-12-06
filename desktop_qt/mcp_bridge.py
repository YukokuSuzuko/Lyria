"""Qt main-thread MCP bridge for Lyria STUDIO v0.6.0."""
from __future__ import annotations

import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import re
import threading
import uuid
from typing import Any

from PySide6.QtCore import QObject, QThread, Qt, Signal

from lyricsync.ass_styles import rgba_to_ass_color
from lyricsync.editing import Editor, History, mapping_text, merge_mappings, split_mapping
from lyricsync.export import (
    project_layout_rows,
    render_lrc,
    render_project_ass,
    render_srt,
    cue_content_lookup,
    cue_display_text,
    validate_project,
)
from lyricsync.mcp_protocol import McpToolError, TOOL_SPECS
from lyricsync.mcp_server import LyriaMcpServer, McpServerConfig
from lyricsync.model import Project, valid_time
from lyricsync.speakers import (
    assign_speaker,
    clear_speaker,
    default_style,
    speaker_name,
    valid_name,
)
from lyricsync.storage import atomic_json
from lyricsync.styles import (
    apply_style,
    current_style_id,
    project_profiles,
    save_project_profiles,
    validate_profiles,
)


_SETTINGS_FILENAME = 'mcp-settings.json'
_DEFAULT_HOST = '127.0.0.1'
_DEFAULT_PORT = 11451

_ALLOWED_APP_COMMANDS = frozenset({
    'stage.set',
    'view.filter',
    'view.layout',
    'row.fillGap',
    'row.restoreDetected',
    'project.rematch',
    'subtitle.move',
    'style.select',
    'error.clear',
    'timeline.clearSelection',
    'fullReview.setSort',
    'review.selectByLayer',
})


def _ass_color_from_input(raw: str) -> str:
    text = raw.strip()
    if re.fullmatch(r'#[0-9A-Fa-f]{6}', text):
        return rgba_to_ass_color(text, 0)
    from lyricsync.ass_styles import normalize_ass_color
    return normalize_ass_color(text)


class McpBridgeController(QObject):
    """Owns the local MCP HTTP server and marshals tool calls onto Qt's UI thread."""

    _dispatch_requested = Signal(object)
    statusChanged = Signal()

    def __init__(self, bridge, parent=None) -> None:
        super().__init__(parent or bridge)
        self._bridge = bridge
        self._settings_path = Path(bridge.storage_dir) / _SETTINGS_FILENAME
        self._lock = threading.Lock()
        self._stopping = False
        self._stop_event = threading.Event()
        self._enabled = False
        self._last_error = ''
        self._config = McpServerConfig(
            host=_DEFAULT_HOST,
            port=_DEFAULT_PORT,
            read_only=True,
            auth_token='',
            allow_python_exec=False,
        )
        self._server: LyriaMcpServer | None = None
        self._dispatch_requested.connect(
            self._on_dispatch_requested,
            Qt.ConnectionType.QueuedConnection,
        )
        self._load_settings()

    # ------------------------------------------------------------------
    # Lifecycle & settings persistence
    # ------------------------------------------------------------------
    def _load_settings(self) -> None:
        if not self._settings_path.is_file():
            return
        try:
            data = json.loads(self._settings_path.read_text(encoding='utf-8-sig'))
        except Exception:
            return
        if not isinstance(data, dict):
            return
        enabled = bool(data.get('enabled', False))
        port = data.get('port', _DEFAULT_PORT)
        if type(port) is not int or not (1024 <= port <= 65535 or port == 0):
            port = _DEFAULT_PORT
        read_only = bool(data.get('read_only', True))
        raw_token = data.get('auth_token', '')
        auth_token = raw_token.strip() if isinstance(raw_token, str) else ''
        allow_python_exec = bool(data.get('allow_python_exec', False)) and (not read_only) and bool(auth_token)
        self._enabled = enabled
        self._config = McpServerConfig(
            host=_DEFAULT_HOST,
            port=port,
            read_only=read_only,
            auth_token=auth_token,
            allow_python_exec=allow_python_exec,
        )

    def _save_settings(self) -> None:
        payload = {
            'enabled': self._enabled,
            'host': self._config.host,
            'port': self._config.port,
            'read_only': self._config.read_only,
            'auth_token': self._config.auth_token,
            'allow_python_exec': self._config.allow_python_exec,
        }
        atomic_json(self._settings_path, payload)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def is_running(self) -> bool:
        return self._server is not None and self._server.is_running

    def current_settings(self) -> dict[str, Any]:
        running = self.is_running
        bound_port = self._server.bound_port if (running and self._server is not None) else self._config.port
        endpoint = self._server.endpoint_url if (running and self._server is not None) else ''
        return {
            'enabled': self._enabled,
            'running': running,
            'host': self._config.host,
            'port': self._config.port,
            'bound_port': bound_port,
            'endpoint_url': endpoint,
            'read_only': self._config.read_only,
            'auth_token': self._config.auth_token,
            'allow_python_exec': self._config.allow_python_exec,
            'last_error': self._last_error,
        }

    def status_snapshot(self) -> dict[str, Any]:
        running = self.is_running
        bound_port = self._server.bound_port if (running and self._server is not None) else self._config.port
        endpoint = self._server.endpoint_url if (running and self._server is not None) else ''
        if running:
            label = 'MCP 仅只读' if self._config.read_only else ('MCP 可写+脚本' if self._config.allow_python_exec else 'MCP 可写入')
        else:
            label = 'MCP 未开启'
        return {
            'enabled': self._enabled,
            'running': running,
            'host': self._config.host,
            'port': bound_port,
            'configuredPort': self._config.port,
            'endpointUrl': endpoint,
            'readOnly': self._config.read_only,
            'hasToken': bool(self._config.auth_token),
            'allowPythonExec': self._config.allow_python_exec,
            'lastError': self._last_error,
            'label': label,
        }

    def client_config_snippet(self, client: str = 'generic') -> dict[str, Any]:
        if self._server is not None and self._server.is_running:
            return self._server.client_config_snippet(client=client)
        preview = LyriaMcpServer(self._config, lambda _n, _a: {})
        return preview.client_config_snippet(client=client)

    def maybe_autostart(self) -> None:
        if not self._enabled or self._stopping:
            return
        try:
            self.start()
        except Exception as exc:
            self._last_error = f'MCP 服务启动失败：{exc}'
            self._notify_bridge()

    def start(self) -> tuple[str, int]:
        if self._stopping:
            raise RuntimeError('主窗口正在关闭，无法启动 MCP 服务。')
        if self._server is not None and self._server.is_running:
            return self._config.host, self._server.bound_port
        self._stop_event.clear()
        server = LyriaMcpServer(self._config, self._dispatch_from_worker)
        host, port = server.start()
        self._server = server
        self._last_error = ''
        self._notify_bridge()
        return host, port

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        server = self._server
        self._server = None
        if server is not None:
            try:
                server.stop(timeout=timeout)
            except Exception:
                pass
        self._notify_bridge()

    def shutdown(self) -> None:
        self._stopping = True
        self.stop(timeout=2.0)

    def apply_settings(
        self,
        *,
        enabled: bool,
        port: int,
        read_only: bool,
        auth_token: str,
        allow_python_exec: bool = False,
        persist: bool = True,
    ) -> dict[str, Any]:
        if type(port) is not int or not (1024 <= port <= 65535 or port == 0):
            raise ValueError('端口号必须为 1024 至 65535 之间的整数（或 0 表示随机端口）。')
        clean_token = (auth_token or '').strip()
        if any(ord(ch) < 32 for ch in clean_token):
            raise ValueError('访问令牌不能包含控制字符。')
        allow_py = bool(allow_python_exec)
        if allow_py:
            if read_only:
                raise ValueError('开启高级脚本执行前必须先取消只读安全模式。')
            if not clean_token:
                raise ValueError('开启高级脚本执行前必须先设置访问令牌。')

        new_config = McpServerConfig(
            host=_DEFAULT_HOST,
            port=port,
            read_only=bool(read_only),
            auth_token=clean_token,
            allow_python_exec=allow_py,
        )
        old_config = self._config
        old_enabled = self._enabled

        try:
            if not enabled:
                self._enabled = False
                self._config = new_config
                self._last_error = ''
                self.stop()
            elif (
                self._server is not None
                and self._server.is_running
                and new_config.port == old_config.port
            ):
                self._enabled = True
                self._config = new_config
                self._server.update_runtime_policy(
                    read_only=new_config.read_only,
                    auth_token=new_config.auth_token,
                    allow_python_exec=new_config.allow_python_exec,
                )
                self._last_error = ''
            else:
                self.stop()
                self._enabled = True
                self._config = new_config
                self.start()
        except Exception as exc:
            self._enabled = old_enabled
            self._config = old_config
            self._last_error = str(exc)
            self._notify_bridge()
            raise

        if persist:
            self._save_settings()
        self._notify_bridge()
        return self.current_settings()

    def _notify_bridge(self) -> None:
        self.statusChanged.emit()
        if getattr(self._bridge, '_state', None) is not None and not self._stopping:
            try:
                self._bridge._refresh(False)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Worker -> Qt UI thread dispatch
    # ------------------------------------------------------------------
    def _dispatch_from_worker(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if self._stopping:
            raise McpToolError('SERVER_STOPPING', 'Lyria MCP 服务正在关闭。')
        if QThread.currentThread() == self.thread():
            return self._execute_tool(tool_name, arguments)

        if tool_name == 'lyria_probe_video_encoders':
            return self._tool_probe_video_encoders(arguments)

        if tool_name == 'lyria_export_hardsub_video':
            from lyricsync.hardsub_burn import HardsubCancelledError, burn_hardsub_video
            prep = self._marshal_to_ui('lyria_export_hardsub_video:__prepare__', arguments)
            try:
                return burn_hardsub_video(
                    prep['project'],
                    video_path=prep['video_path'],
                    output_path=prep['output_path'],
                    frame_index=prep['frame_index'],
                    container=prep['container'],
                    encoder=prep['encoder'],
                    codec_family=prep['codec_family'],
                    quality=prep['quality'],
                    audio_mode=prep['audio_mode'],
                    include_draft=prep['draft'],
                    skip_missing_times=prep['skip_missing'],
                    cancel_event=self._stop_event,
                    measure_width=prep['measure_width'],
                )
            except (ValueError, FileNotFoundError, FileExistsError, RuntimeError, HardsubCancelledError) as exc:
                raise McpToolError('HARDSUB_FAILED', str(exc)) from exc

        return self._marshal_to_ui(tool_name, arguments)

    def _marshal_to_ui(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        done = threading.Event()
        cancel_flag = threading.Event()
        holder: dict[str, Any] = {}
        self._dispatch_requested.emit((tool_name, arguments, done, holder, cancel_flag))
        wait_timeout = max(1.0, float(self._config.dispatch_timeout_seconds) + 0.5)
        if not done.wait(timeout=wait_timeout):
            cancel_flag.set()
            raise McpToolError('DISPATCH_TIMEOUT', '等待桌面端主线程响应超时，待执行操作已取消。')
        if 'error' in holder:
            raise holder['error']
        return holder['result']

    def _on_dispatch_requested(self, payload: object) -> None:
        tool_name, arguments, done, holder, cancel_flag = payload
        try:
            if self._stopping or cancel_flag.is_set():
                holder['error'] = McpToolError('DISPATCH_TIMEOUT', '调度已取消或服务正在关闭。')
                return
            if tool_name == 'lyria_export_hardsub_video:__prepare__':
                holder['result'] = self._prepare_hardsub_export(arguments)
            else:
                holder['result'] = self._execute_tool(tool_name, arguments)
        except McpToolError as exc:
            holder['error'] = exc
        except ValueError as exc:
            holder['error'] = McpToolError('INVALID_OPERATION', str(exc))
        except Exception as exc:
            holder['error'] = McpToolError('INTERNAL_ERROR', f'执行 MCP 工具失败：{exc}')
        finally:
            done.set()

    def _execute_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        handler = self._HANDLERS.get(tool_name)
        if handler is None:
            raise McpToolError('UNKNOWN_TOOL', f'未实现工具 {tool_name!r}')
        return handler(self, arguments)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _locked_ids(project: Project) -> set[str]:
        return set(project.settings.get('manual_locked_ids', []))

    @classmethod
    def _is_locked(cls, project: Project, cue_id: str) -> bool:
        return cue_id in cls._locked_ids(project)

    def _require_editable(self) -> None:
        if self._bridge._candidate_source != 'main' or self._bridge._alignment_preview.active:
            raise McpToolError(
                'PREVIEW_ACTIVE',
                '当前正在预览 AI 建议或候选分支，请先应用或切回主时间轴后再通过 MCP 修改。',
            )
        if self._bridge._editor_active or self._bridge._editor_composing:
            raise McpToolError(
                'EDITOR_BUSY',
                '桌面端正在进行字幕行内输入，请先退出当前编辑框后再通过 MCP 修改。',
            )

    @staticmethod
    def _get_row(project: Project, cue_id: str):
        row = next((m for m in project.mappings if m.id == cue_id), None)
        if row is None:
            raise McpToolError('CUE_NOT_FOUND', f'未找到字幕句：{cue_id}', {'cue_id': cue_id})
        return row

    @staticmethod
    def _ensure_not_locked(project: Project, cue_ids: list[str]) -> None:
        locked = set(project.settings.get('manual_locked_ids', []))
        blocked = [cid for cid in cue_ids if cid in locked]
        if blocked:
            raise McpToolError(
                'LOCKED_CUE',
                '目标字幕包含已锁定句，请先解锁后再修改。',
                {'locked_cue_ids': blocked},
            )

    def _ordered_mappings(self, project: Project):
        """Match the review/timeline display order (timed rows sorted by start, untimed attached)."""
        index = self._bridge.media_controller.index
        leading = []
        groups = []
        for m in project.mappings:
            if valid_time(m.start, m.end) and m.start is not None:
                key = index.first(m.start) if index is not None else m.start
                groups.append((key, [m]))
            elif groups:
                groups[-1][1].append(m)
            else:
                leading.append(m)
        return leading + [m for _, grp in sorted(groups, key=lambda pair: pair[0]) for m in grp]

    def _resolve_frame_interval(self, start_frame: int, end_frame: int) -> tuple[float, float]:
        index = self._bridge.media_controller.index
        if index is None:
            raise McpToolError('NO_MEDIA_INDEX', '尚未载入视频或帧索引未就绪，请先载入视频或改用秒数。')
        try:
            return index.interval(start_frame, end_frame)
        except (ValueError, IndexError) as exc:
            raise McpToolError('INVALID_ARGUMENTS', str(exc)) from exc

    @staticmethod
    def _cue_duration(row) -> float | None:
        if valid_time(row.start, row.end):
            return round(row.end - row.start, 4)
        return None

    def _cue_summary(
        self,
        project: Project,
        row,
        index_num: int,
        translations: dict[str, str],
        profiles: dict[str, dict[str, Any]],
        locked_ids: set[str],
    ) -> dict[str, Any]:
        text = mapping_text(project, row, translations)
        style_label = profiles.get(row.style_id, {}).get(
            'name',
            '个人样式' if row.speaker_style else '默认样式',
        )
        index = self._bridge.media_controller.index
        first_frame = 0
        last_frame = 0
        if index is not None and valid_time(row.start, row.end):
            try:
                first_frame, last_frame = index.frame_span(row.start, row.end)
            except Exception:
                pass
        effects = (project.settings.get('cue_ass_effects') or {}).get(row.id, {})
        return {
            'index': index_num,
            'cue_id': row.id,
            'text': text,
            'start': row.start,
            'end': row.end,
            'start_frame': first_frame,
            'end_frame': last_frame,
            'duration': self._cue_duration(row),
            'confirmed': bool(row.confirmed),
            'locked': row.id in locked_ids,
            'protected': bool(row.locked),
            'ignored': bool(row.ignored),
            'untimed': row.start is None and row.end is None,
            'human_edited': bool(row.human_edited),
            'text_role': row.text_role,
            'speaker_id': row.speaker_id,
            'speaker_name': speaker_name(project, row),
            'style_id': row.style_id,
            'style_name': style_label,
            'ass_effects': deepcopy(effects) if isinstance(effects, dict) else {},
        }

    def _finish_mutation(self, label: str = '') -> None:
        self._bridge._changed()
        if label:
            self._bridge._message(label)

    @staticmethod
    def _resolve_speaker_name(project: Project, speaker_key: str) -> str:
        clean = valid_name(speaker_key)
        profiles = project.settings.get('speaker_profiles', {})
        if speaker_key in profiles and isinstance(profiles[speaker_key], dict):
            legacy = profiles[speaker_key].get('name', '').strip()
            if legacy:
                return legacy
        return clean

    @staticmethod
    def _resolve_style_id(project: Project, style_key: str) -> str:
        profiles = project_profiles(project)
        if style_key in profiles:
            return style_key
        matches = [sid for sid, spec in profiles.items() if spec.get('name') == style_key]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise McpToolError('AMBIGUOUS_STYLE', f'存在多个名为 {style_key!r} 的样式，请使用样式 ID。')
        raise McpToolError('STYLE_NOT_FOUND', f'未找到样式：{style_key}', {'style_name': style_key})

    # ------------------------------------------------------------------
    # Read-only tools (10)
    # ------------------------------------------------------------------
    def _tool_get_project_summary(self, _args: dict[str, Any]) -> dict[str, Any]:
        p = self._bridge._display_project()
        locked_ids = self._locked_ids(p)
        cues = p.mappings
        timed_count = sum(1 for m in cues if valid_time(m.start, m.end))
        untimed_count = sum(1 for m in cues if m.start is None and m.end is None)
        confirmed_count = sum(1 for m in cues if m.confirmed)
        locked_count = sum(1 for m in cues if m.id in locked_ids)
        ignored_count = sum(1 for m in cues if m.ignored)
        empty_count = sum(1 for m in cues if not mapping_text(p, m).strip())
        media = self._bridge.media_controller.snapshot()
        return {
            'project_name': Path(self._bridge.path).name if self._bridge.path else '未保存工程',
            'project_path': self._bridge.path or '',
            'stage': self._bridge.stage,
            'entry_mode': self._bridge._entry_mode,
            'candidate_source': self._bridge._candidate_source,
            'alignment_preview_active': bool(self._bridge._alignment_preview.active),
            'video': dict(p.video),
            'inputs': dict(p.inputs),
            'duration_seconds': media.get('durationSeconds') or p.video.get('duration') or 0.0,
            'counts': {
                'total_cues': len(cues),
                'timed_cues': timed_count,
                'untimed_cues': untimed_count,
                'confirmed_cues': confirmed_count,
                'unconfirmed_cues': len(cues) - confirmed_count,
                'locked_cues': locked_count,
                'ignored_cues': ignored_count,
                'empty_cues': empty_count,
                'lyrics': len(p.lyrics),
                'translations': len(p.translations),
                'visuals': len(p.visuals),
            },
            'history': {
                'undo_count': len(self._bridge.history.undo_stack),
                'redo_count': len(self._bridge.history.redo_stack),
                'can_undo': bool(self._bridge.history.undo_stack),
                'can_redo': bool(self._bridge.history.redo_stack),
            },
            'mcp': self.status_snapshot(),
        }

    def _tool_list_cues(self, args: dict[str, Any]) -> dict[str, Any]:
        p = self._bridge._display_project()
        translations = {t.id: t.text for t in p.translations}
        profiles = project_profiles(p)
        locked_ids = self._locked_ids(p)
        flt = args.get('filter', 'all')
        speaker_filter = args.get('speaker_id')
        collapse_fx = bool(args.get('collapse_fx_layers', False))
        ordered = self._ordered_mappings(p)

        collapsed_group_map: dict[str, dict[str, Any]] = {}
        if collapse_fx:
            try:
                from lyricsync.layer_groups import build_layer_groups, visible_mappings_when_collapsed
                groups = build_layer_groups(p)
                collapsed_group_map = {g.primary_id: g.to_dict() for g in groups}
                keep_ids = {m.id for m in visible_mappings_when_collapsed(p)}
                ordered = [r for r in ordered if r.id in keep_ids]
            except ImportError:
                pass

        items = []
        for idx, row in enumerate(ordered, 1):
            if flt == 'unconfirmed' and row.confirmed:
                continue
            if flt == 'confirmed' and not row.confirmed:
                continue
            if flt == 'locked' and row.id not in locked_ids:
                continue
            if flt == 'untimed' and not (row.start is None and row.end is None):
                continue
            if flt == 'ignored' and not row.ignored:
                continue
            if flt == 'overlap':
                row_meta = next((r for r in self._bridge._all_rows if r['id'] == row.id), None)
                if not (row_meta and row_meta.get('overlap')):
                    continue
            if flt == 'issues' and (valid_time(row.start, row.end) and mapping_text(p, row, translations).strip()):
                continue
            if speaker_filter is not None:
                row_speaker = speaker_name(p, row)
                if speaker_filter not in (row.speaker_id, row_speaker):
                    continue
            summary = self._cue_summary(p, row, idx, translations, profiles, locked_ids)
            if collapse_fx and row.id in collapsed_group_map:
                summary['layer_group'] = collapsed_group_map[row.id]
            items.append(summary)

        offset = int(args.get('offset', 0))
        limit = int(args.get('limit', 50))
        sliced = items[offset:offset + limit]
        return {
            'total': len(items),
            'offset': offset,
            'limit': limit,
            'has_more': offset + len(sliced) < len(items),
            'cues': sliced,
        }

    def _tool_get_cue(self, args: dict[str, Any]) -> dict[str, Any]:
        p = self._bridge._display_project()
        cue_id = args['cue_id']
        row = self._get_row(p, cue_id)
        translations = {t.id: t.text for t in p.translations}
        lyrics = {l.id: l.text for l in p.lyrics}
        visuals = {v.id: v for v in p.visuals}
        profiles = project_profiles(p)
        locked_ids = self._locked_ids(p)
        ordered = self._ordered_mappings(p)
        idx = next((i for i, m in enumerate(ordered, 1) if m.id == cue_id), 1)
        info = self._cue_summary(p, row, idx, translations, profiles, locked_ids)
        info.update({
            'text_override': row.text_override,
            'method': row.method,
            'reasons': list(row.reasons),
            'confidence': row.confidence,
            'lyric_texts': [lyrics[i] for i in row.lyric_ids if i in lyrics],
            'translation_texts': [translations[i] for i in row.translation_ids if i in translations],
            'visual_records': [
                {'id': vid, 'start': visuals[vid].start, 'end': visuals[vid].end, 'text': visuals[vid].text}
                for vid in row.visual_ids if vid in visuals
            ],
            'style_overrides': deepcopy(row.style_overrides),
        })
        return info

    def _tool_search_cues(self, args: dict[str, Any]) -> dict[str, Any]:
        p = self._bridge._display_project()
        query = args.get('query')
        use_regex = bool(args.get('regex', False))
        time_from = args.get('time_from')
        time_to = args.get('time_to')
        limit = int(args.get('limit', 30))

        pattern = None
        if query is not None and use_regex:
            try:
                pattern = re.compile(query, re.IGNORECASE)
            except re.error as exc:
                raise McpToolError('INVALID_ARGUMENTS', f'正则表达式无效：{exc}')

        translations = {t.id: t.text for t in p.translations}
        profiles = project_profiles(p)
        locked_ids = self._locked_ids(p)
        matches = []
        for idx, row in enumerate(self._ordered_mappings(p), 1):
            text = mapping_text(p, row, translations)
            if query is not None:
                if pattern is not None:
                    if not pattern.search(text):
                        continue
                elif query.lower() not in text.lower():
                    continue
            if time_from is not None:
                if row.end is None or row.end < time_from:
                    continue
            if time_to is not None:
                if row.start is None or row.start > time_to:
                    continue
            matches.append(self._cue_summary(p, row, idx, translations, profiles, locked_ids))
            if len(matches) >= limit:
                break

        return {'total_returned': len(matches), 'cues': matches}

    def _tool_check_issues(self, args: dict[str, Any]) -> dict[str, Any]:
        p = self._bridge._display_project()
        max_chars = int(args.get('max_chars_per_line', 28))
        min_dur = float(args.get('min_duration', 0.3))
        max_dur = float(args.get('max_duration', 12.0))
        translations = {t.id: t.text for t in p.translations}
        issues: list[dict[str, Any]] = []

        timed_rows: list[tuple[int, Any]] = []
        for idx, row in enumerate(self._ordered_mappings(p), 1):
            text = mapping_text(p, row, translations)
            stripped = text.strip()
            if not stripped:
                issues.append({
                    'type': 'empty_text',
                    'severity': 'warning',
                    'cue_id': row.id,
                    'index': idx,
                    'message': '字幕正文为空',
                })
            else:
                max_line = max((len(line) for line in stripped.splitlines()), default=0)
                if max_line > max_chars:
                    issues.append({
                        'type': 'line_too_long',
                        'severity': 'info',
                        'cue_id': row.id,
                        'index': idx,
                        'line_length': max_line,
                        'message': f'单行字符数 {max_line} 超过阈值 {max_chars}',
                    })

            if row.start is None or row.end is None:
                issues.append({
                    'type': 'untimed',
                    'severity': 'warning',
                    'cue_id': row.id,
                    'index': idx,
                    'message': '缺少起止时间轴',
                })
            elif not valid_time(row.start, row.end):
                issues.append({
                    'type': 'invalid_time',
                    'severity': 'error',
                    'cue_id': row.id,
                    'index': idx,
                    'message': '时间区间无效（结束时间需大于开始时间）',
                })
            else:
                dur = row.end - row.start
                if dur < min_dur - 1e-6:
                    issues.append({
                        'type': 'too_short',
                        'severity': 'warning',
                        'cue_id': row.id,
                        'index': idx,
                        'duration': round(dur, 4),
                        'message': f'时长 {dur:.2f}s 短于 {min_dur:.2f}s',
                    })
                elif dur > max_dur + 1e-6:
                    issues.append({
                        'type': 'too_long',
                        'severity': 'info',
                        'cue_id': row.id,
                        'index': idx,
                        'duration': round(dur, 4),
                        'message': f'时长 {dur:.2f}s 长于 {max_dur:.2f}s',
                    })
                timed_rows.append((idx, row))

        timed_rows.sort(key=lambda pair: (pair[1].start, pair[1].end))
        for (i_a, a), (i_b, b) in zip(timed_rows, timed_rows[1:]):
            if a.end > b.start + 1e-6 and a.text_role == b.text_role:
                issues.append({
                    'type': 'overlap',
                    'severity': 'warning',
                    'cue_id': b.id,
                    'previous_cue_id': a.id,
                    'index': i_b,
                    'overlap_seconds': round(a.end - b.start, 4),
                    'message': f'第 {i_a} 句与第 {i_b} 句存在时间重叠',
                })

        return {'issue_count': len(issues), 'issues': issues}

    def _tool_list_speakers_and_styles(self, _args: dict[str, Any]) -> dict[str, Any]:
        p = self._bridge._display_project()
        from .review_actions import choices
        speaker_items = []
        counts: dict[str, int] = {}
        for row in p.mappings:
            name = speaker_name(p, row)
            if name:
                counts[name] = counts.get(name, 0) + 1
        for option in choices(p):
            name = option['name']
            speaker_items.append({'speaker_id': name, 'name': name, 'cue_count': counts.get(name, 0)})

        profiles = project_profiles(p)
        active_style = current_style_id(p)
        style_items = [
            {
                'style_id': sid,
                'style_name': spec.get('name', sid),
                'is_current': sid == active_style,
                'style': deepcopy(spec.get('style', {})),
                'ass': deepcopy(spec.get('ass', {})),
            }
            for sid, spec in profiles.items()
        ]
        return {'current_style_id': active_style, 'speakers': speaker_items, 'styles': style_items}

    def _tool_get_playback_state(self, _args: dict[str, Any]) -> dict[str, Any]:
        media = self._bridge.media_controller.snapshot()
        return {
            'selected_cue_id': self._bridge.selected or '',
            'multi_selected_cue_ids': sorted(self._bridge._multi_selected),
            'playing': bool(media.get('playing', False)),
            'position_seconds': float(media.get('positionSeconds', 0.0) or 0.0),
            'duration_seconds': float(media.get('durationSeconds', 0.0) or 0.0),
            'displayed_frame': int(media.get('displayedFrame', 0) or 0),
            'stage': self._bridge.stage,
            'has_media': bool(media.get('hasMedia', False)),
        }

    def _tool_get_history_summary(self, args: dict[str, Any]) -> dict[str, Any]:
        limit = int(args.get('limit', 20))
        undo_labels = [label for label, _ in reversed(self._bridge.history.undo_stack)][:limit]
        redo_labels = [label for label, _ in reversed(self._bridge.history.redo_stack)][:limit]
        return {
            'can_undo': bool(self._bridge.history.undo_stack),
            'can_redo': bool(self._bridge.history.redo_stack),
            'undo_count': len(self._bridge.history.undo_stack),
            'redo_count': len(self._bridge.history.redo_stack),
            'undo_labels': undo_labels,
            'redo_labels': redo_labels,
        }

    def _tool_preview_export(self, args: dict[str, Any]) -> dict[str, Any]:
        p = self._bridge._display_project()
        fmt = args['format']
        bilingual = bool(args.get('bilingual', True))
        include_draft = bool(args.get('include_draft', False))
        max_lines = int(args.get('max_lines', 80))

        problems = validate_project(p, draft=include_draft)
        if not include_draft and problems:
            raise McpToolError('EXPORT_VALIDATION_FAILED', '；'.join(problems), {'problems': problems})

        translations = {t.id: t.text for t in p.translations}
        lookup = cue_content_lookup(p)
        mode = p.settings.get('subtitle_content_mode', 'bilingual_source_first') if bilingual else 'main'

        if fmt == 'ass':
            omitted = tuple(
                m.id
                for m in p.mappings
                if m.ignored or not valid_time(m.start, m.end) or not mapping_text(p, m, translations).strip()
            )
            rows = project_layout_rows(p, frame_index=self._bridge.media_controller.index, omitted_ids=omitted, content_mode=mode)
            if not rows:
                raise McpToolError('EXPORT_EMPTY', '当前没有可导出的带时间轴字幕。')
            rendered = render_project_ass(p, frame_index=self._bridge.media_controller.index, omitted_ids=omitted, content_mode=mode)
            included = len(rows)
        else:
            entries = []
            for row in p.mappings:
                if row.ignored or not valid_time(row.start, row.end):
                    continue
                text = cue_display_text(p, row, mode, lookup=lookup, separator=' / ' if fmt == 'lrc' else '\n')
                if text:
                    entries.append((row.start, row.end, text))
            if not entries:
                raise McpToolError('EXPORT_EMPTY', '当前没有可导出的带时间轴字幕。')
            rendered = render_srt(entries) if fmt == 'srt' else render_lrc(entries)
            included = len(entries)

        all_lines = rendered.splitlines()
        truncated = len(all_lines) > max_lines
        preview_text = '\n'.join(all_lines[:max_lines])
        return {
            'format': fmt,
            'bilingual': bilingual,
            'include_draft': include_draft,
            'included_cues': included,
            'total_lines': len(all_lines),
            'truncated': truncated,
            'warnings': problems,
            'preview': preview_text,
        }

    def _tool_get_settings(self, _args: dict[str, Any]) -> dict[str, Any]:
        s = self._bridge.document.project.settings
        return {
            'stage': self._bridge.stage,
            'subtitle_position': s.get('subtitle_position', 'bottom'),
            'subtitle_alignment': s.get('subtitle_custom_alignment', 8 if s.get('subtitle_position') == 'top' else 2),
            'subtitle_height_percent': float(s.get('subtitle_height_percent', 80.0)),
            'subtitle_horizontal_percent': float(s.get('subtitle_horizontal_percent', 50.0)),
            'font': s.get('font', 'Microsoft YaHei'),
            'font_size': s.get('font_size'),
            'subtitle_preview': bool(s.get('subtitle_preview', True)),
            'libass_preview': bool(s.get('libass_preview', True)),
            'language': s.get('language', 'jpn+eng'),
            'ocr_engine': s.get('engine', 'rapidocr'),
        }

    # ------------------------------------------------------------------
    # Write tools (16)
    # ------------------------------------------------------------------
    def _tool_update_cue_text(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        cue_id = args['cue_id']
        text = args['text']
        clear_override = bool(args.get('clear_override', False))
        p = self._bridge.document.project
        self._get_row(p, cue_id)
        self._ensure_not_locked(p, [cue_id])

        if clear_override:
            with self._bridge.history.transaction(p, '清除手动字幕覆盖') as draft:
                draft_row = next(m for m in draft.mappings if m.id == cue_id)
                draft_row.text_override = None
                draft_row.human_edited = True
            self._finish_mutation('已恢复原始译文（可通过撤销恢复）')
        else:
            changed = self._bridge.editor.set_text(cue_id, text)
            if changed:
                self._bridge._hold_playing_interval()

        updated_row = self._get_row(self._bridge.document.project, cue_id)
        return {
            'cue_id': cue_id,
            'text': mapping_text(self._bridge.document.project, updated_row),
            'clear_override': clear_override,
        }

    def _tool_update_cue_time(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        cue_id = args['cue_id']
        clear_timing = bool(args.get('clear_timing', False))
        p = self._bridge.document.project
        self._get_row(p, cue_id)
        self._ensure_not_locked(p, [cue_id])

        if clear_timing:
            with self._bridge.history.transaction(p, '清除字幕时间轴') as draft:
                draft_row = next(m for m in draft.mappings if m.id == cue_id)
                draft_row.start = None
                draft_row.end = None
                draft_row.confirmed = False
                draft_row.human_edited = True
            self._finish_mutation('已清除该句时间轴')
        else:
            row = self._get_row(p, cue_id)
            updates: dict[str, float] = {}
            if 'start_frame' in args or 'end_frame' in args:
                index = self._bridge.media_controller.index
                if index is None:
                    raise McpToolError('NO_MEDIA_INDEX', '尚未载入视频或帧索引未就绪，请改用秒数。')
                cur_first = index.first(row.start) if row.start is not None else None
                cur_last = index.last(row.end) if row.end is not None else None
                f_start = args.get('start_frame', cur_first)
                f_end = args.get('end_frame', cur_last)
                if f_start is None or f_end is None:
                    raise McpToolError('INVALID_ARGUMENTS', '当前句缺少时间轴，必须同时提供 start_frame 和 end_frame。')
                s_sec, e_sec = self._resolve_frame_interval(int(f_start), int(f_end))
                updates = {'start': s_sec, 'end': e_sec}
            else:
                if 'start' in args:
                    updates['start'] = float(args['start'])
                if 'end' in args:
                    updates['end'] = float(args['end'])
                if not updates:
                    raise McpToolError('INVALID_ARGUMENTS', '请提供 start/end 或 start_frame/end_frame，或设置 clear_timing=true。')
                new_start = updates.get('start', row.start)
                new_end = updates.get('end', row.end)
                if new_start is None or new_end is None:
                    raise McpToolError('INVALID_ARGUMENTS', '当前句缺少时间轴，必须同时提供起止时间。')
            self._bridge.editor.set_time(cue_id, **updates)

        updated_row = self._get_row(self._bridge.document.project, cue_id)
        return {
            'cue_id': cue_id,
            'start': updated_row.start,
            'end': updated_row.end,
            'duration': self._cue_duration(updated_row),
        }

    def _tool_batch_update_cues(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        edits: list[dict[str, Any]] = args['edits']
        history_label = args.get('history_label') or 'AI 批量修改字幕'
        p = self._bridge.document.project
        candidate = Project.from_dict(p.to_dict())
        rows_by_id = {m.id: m for m in candidate.mappings}
        locked = self._locked_ids(candidate)
        translations = {t.id: t.text for t in candidate.translations}
        duration_limit = candidate.video.get('duration') or None

        touched_ids: list[str] = []
        for item in edits:
            cid = item['cue_id']
            if cid not in rows_by_id:
                raise McpToolError('CUE_NOT_FOUND', f'未找到字幕句：{cid}', {'cue_id': cid})
            if cid in locked:
                raise McpToolError('LOCKED_CUE', f'字幕句 {cid} 已锁定，批量操作已整体拒绝。', {'cue_id': cid})
            row = rows_by_id[cid]

            if 'text' in item:
                new_text = item['text']
                if not isinstance(new_text, str):
                    raise McpToolError('INVALID_ARGUMENTS', f'{cid} 的 text 必须为字符串。')
                if mapping_text(candidate, row, translations) != new_text:
                    row.text_override = new_text
                    row.human_edited = True
                    row.locked = True
                    row.confirmed = False

            if 'start' in item or 'end' in item:
                new_start = float(item['start']) if 'start' in item else row.start
                new_end = float(item['end']) if 'end' in item else row.end
                if new_start is None or new_end is None or new_end <= new_start:
                    raise McpToolError('INVALID_ARGUMENTS', f'{cid} 的时间区间无效：end 必须大于 start。')
                if duration_limit and new_end > duration_limit + 1e-6:
                    raise McpToolError('INVALID_ARGUMENTS', f'{cid} 的结束时间超出媒体总时长。')
                row.start = new_start
                row.end = new_end
                row.human_edited = True
                row.locked = True
                row.confirmed = False

            if 'confirmed' in item:
                val = bool(item['confirmed'])
                if val and (not valid_time(row.start, row.end) or not mapping_text(candidate, row, translations).strip()):
                    raise McpToolError('INVALID_OPERATION', f'{cid} 缺少有效正文或时间，无法设为已确认。')
                row.confirmed = val
                row.locked = val

            touched_ids.append(cid)

        if not self._bridge._adopt_project(candidate, history_label):
            raise McpToolError('INVALID_OPERATION', '批量修改后的工程校验失败，已回滚。')
        self._finish_mutation(f'{history_label}（共 {len(touched_ids)} 句，可一步撤销）')
        return {'updated_count': len(touched_ids), 'updated_cue_ids': touched_ids, 'history_label': history_label}

    def _tool_confirm_cues(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        cue_ids: list[str] = list(dict.fromkeys(args['cue_ids']))
        confirmed = bool(args.get('confirmed', True))
        p = self._bridge.document.project
        rows = {m.id: m for m in p.mappings}
        for cid in cue_ids:
            if cid not in rows:
                raise McpToolError('CUE_NOT_FOUND', f'未找到字幕句：{cid}', {'cue_id': cid})
        self._ensure_not_locked(p, cue_ids)

        label = '确认字幕' if confirmed else '取消确认'
        with self._bridge.history.transaction(p, label) as draft:
            draft_rows = {m.id: m for m in draft.mappings}
            translations = {t.id: t.text for t in draft.translations}
            for cid in cue_ids:
                row = draft_rows[cid]
                if confirmed and (not valid_time(row.start, row.end) or not mapping_text(draft, row, translations).strip()):
                    raise ValueError(f'字幕句 {cid} 缺少文字或有效起止时间，无法确认。')
                row.confirmed = confirmed
                row.locked = confirmed
        self._finish_mutation(f'已{"确认" if confirmed else "取消确认"} {len(cue_ids)} 句字幕')
        return {'cue_ids': cue_ids, 'confirmed': confirmed}

    def _tool_set_cue_lock(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        cue_ids: list[str] = list(dict.fromkeys(args['cue_ids']))
        locked_target = bool(args['locked'])
        p = self._bridge.document.project
        rows = {m.id: m for m in p.mappings}
        for cid in cue_ids:
            if cid not in rows:
                raise McpToolError('CUE_NOT_FOUND', f'未找到字幕句：{cid}', {'cue_id': cid})

        with self._bridge.history.transaction(p, '锁定字幕' if locked_target else '解锁字幕') as draft:
            locked = set(draft.settings.get('manual_locked_ids', []))
            for cid in cue_ids:
                if locked_target:
                    locked.add(cid)
                else:
                    locked.discard(cid)
            draft.settings['manual_locked_ids'] = sorted(locked)
        self._finish_mutation(f'已{"锁定" if locked_target else "解锁"} {len(cue_ids)} 句字幕')
        return {'cue_ids': cue_ids, 'locked': locked_target}

    def _tool_assign_speaker_or_style(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        cue_ids: list[str] = list(dict.fromkeys(args['cue_ids']))
        has_speaker = 'speaker_id' in args
        has_style = 'style_name' in args
        p = self._bridge.document.project
        rows = {m.id: m for m in p.mappings}
        for cid in cue_ids:
            if cid not in rows:
                raise McpToolError('CUE_NOT_FOUND', f'未找到字幕句：{cid}', {'cue_id': cid})
        self._ensure_not_locked(p, cue_ids)

        candidate = Project.from_dict(p.to_dict())
        scratch_history = History()
        resolved_speaker = None
        applied_style_id = None

        if has_speaker:
            resolved_speaker = self._resolve_speaker_name(candidate, args['speaker_id'])
            if resolved_speaker:
                assign_speaker(candidate, scratch_history, cue_ids, resolved_speaker)
            else:
                clear_speaker(candidate, scratch_history, cue_ids)

        if has_style:
            raw_style = args['style_name']
            applied_style_id = self._resolve_style_id(candidate, raw_style) if raw_style.strip() else current_style_id(candidate)
            apply_style(candidate, scratch_history, cue_ids, applied_style_id)

        if not self._bridge._adopt_project(candidate, '设置说话人或样式'):
            raise McpToolError('INVALID_OPERATION', '更新说话人或样式后的工程校验失败。')

        self._finish_mutation('已更新说话人/样式')
        return {'cue_ids': cue_ids, 'speaker_name': resolved_speaker, 'style_id': applied_style_id}

    def _tool_add_cue(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        p = self._bridge.document.project
        candidate = Project.from_dict(p.to_dict())
        draft_editor = Editor(candidate, History())
        after_cue_id = args.get('after_cue_id')
        if after_cue_id is not None and not any(m.id == after_cue_id for m in candidate.mappings):
            raise McpToolError('CUE_NOT_FOUND', f'未找到前置字幕句：{after_cue_id}', {'cue_id': after_cue_id})

        has_frames = 'start_frame' in args and 'end_frame' in args
        has_secs = 'start' in args and 'end' in args
        start_val: float | None = None
        end_val: float | None = None
        if has_frames:
            start_val, end_val = self._resolve_frame_interval(int(args['start_frame']), int(args['end_frame']))
        elif has_secs:
            start_val = float(args['start'])
            end_val = float(args['end'])
            duration_limit = candidate.video.get('duration') or None
            if duration_limit and end_val > duration_limit + 1e-6:
                raise McpToolError('INVALID_ARGUMENTS', '结束时间超出媒体总时长。')

        before_id = None
        if after_cue_id is None and start_val is not None:
            before_id = next(
                (m.id for m in candidate.mappings if valid_time(m.start, m.end) and m.start > start_val),
                None,
            )

        row = draft_editor.insert_blank(
            after=after_cue_id,
            fill_available_gap=not (has_secs or has_frames),
            before=before_id,
        )
        text = args.get('text', '')
        if text:
            row.text_override = text
        if start_val is not None and end_val is not None:
            row.start = start_val
            row.end = end_val
        if 'speaker_id' in args:
            resolved_speaker = self._resolve_speaker_name(candidate, args['speaker_id'])
            row.speaker_id = ''
            row.speaker_name = resolved_speaker
        if 'style_name' in args and args['style_name'].strip():
            sid = self._resolve_style_id(candidate, args['style_name'])
            profiles = project_profiles(candidate)
            row.style_id = sid
            row.speaker_style = deepcopy(profiles[sid]['style'])

        if not self._bridge._adopt_project(candidate, '新增字幕句'):
            raise McpToolError('INVALID_OPERATION', '新增字幕后的工程校验失败。')
        self._bridge._hold_selection(row.id)
        self._finish_mutation('已新增字幕句')
        index = self._bridge.media_controller.index
        f_first, f_last = (0, 0)
        if index is not None and valid_time(row.start, row.end):
            try:
                f_first, f_last = index.frame_span(row.start, row.end)
            except Exception:
                pass
        return {
            'cue_id': row.id,
            'text': mapping_text(self._bridge.document.project, self._get_row(self._bridge.document.project, row.id)),
            'start': row.start,
            'end': row.end,
            'start_frame': f_first,
            'end_frame': f_last,
        }

    def _tool_split_or_merge_cues(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        action = args['action']
        cue_ids: list[str] = list(dict.fromkeys(args['cue_ids']))
        p = self._bridge.document.project
        rows = {m.id: m for m in p.mappings}
        for cid in cue_ids:
            if cid not in rows:
                raise McpToolError('CUE_NOT_FOUND', f'未找到字幕句：{cid}', {'cue_id': cid})
        self._ensure_not_locked(p, cue_ids)

        candidate = Project.from_dict(p.to_dict())
        if action == 'split':
            if len(cue_ids) != 1:
                raise McpToolError('INVALID_ARGUMENTS', 'split 操作每次只能指定 1 条 cue_id。')
            target = next(m for m in candidate.mappings if m.id == cue_ids[0])
            text = mapping_text(candidate, target)
            if len(text) < 2:
                raise McpToolError('INVALID_OPERATION', '字幕正文过短，无法拆分为两句。')
            char_idx = args.get('split_char_index')
            if char_idx is None:
                char_idx = max(1, min(len(text) - 1, len(text) // 2))
            if not (0 < char_idx < len(text)) or not text[:char_idx].strip() or not text[char_idx:].strip():
                raise McpToolError('INVALID_OPERATION', '拆分位置两侧必须均有非空正文。')

            cut_time = args.get('split_time')
            if valid_time(target.start, target.end):
                if cut_time is None:
                    cut_time = round((target.start + target.end) / 2.0, 4)
                if not (target.start < cut_time < target.end):
                    raise McpToolError('INVALID_ARGUMENTS', 'split_time 必须严格位于该句起止时间之间。')

            left_row, right_row = split_mapping(candidate, target.id, char_idx, cut=cut_time)
            if not self._bridge._adopt_project(candidate, '拆分字幕句'):
                raise McpToolError('INVALID_OPERATION', '拆分字幕后的工程校验失败。')
            self._bridge._hold_selection(left_row.id)
            self._finish_mutation('已拆分为两句字幕')
            return {'action': 'split', 'new_cue_ids': [left_row.id, right_row.id]}

        if action == 'merge':
            if len(cue_ids) < 2:
                raise McpToolError('INVALID_ARGUMENTS', 'merge 操作至少需要 2 条 cue_id。')
            order = [m.id for m in candidate.mappings]
            merged = merge_mappings(candidate, cue_ids, order=order)
            if not self._bridge._adopt_project(candidate, '合并字幕句'):
                raise McpToolError('INVALID_OPERATION', '合并字幕后的工程校验失败。')
            self._bridge._hold_selection(merged.id)
            self._bridge._multi_selected.clear()
            self._finish_mutation('已合并所选字幕句')
            return {'action': 'merge', 'merged_cue_id': merged.id}

        if action == 'delete':
            draft_editor = Editor(candidate, History())
            for cid in cue_ids:
                draft_editor.delete_mapping(cid)
            if not self._bridge._adopt_project(candidate, '删除字幕句'):
                raise McpToolError('INVALID_OPERATION', '删除字幕后的工程校验失败。')
            if self._bridge.selected in cue_ids:
                remaining = self._bridge.document.project.mappings
                self._bridge._hold_selection(remaining[0].id if remaining else '')
            self._finish_mutation(f'已删除 {len(cue_ids)} 句字幕')
            return {'action': 'delete', 'deleted_cue_ids': cue_ids}

        raise McpToolError('INVALID_ARGUMENTS', f'不支持的 action：{action}')

    def _tool_seek_and_select(self, args: dict[str, Any]) -> dict[str, Any]:
        p = self._bridge._display_project()
        cue_id = args.get('cue_id')
        time_seconds = args.get('time_seconds')
        frame = args.get('frame')
        index = self._bridge.media_controller.index

        if cue_id is not None:
            row = self._get_row(p, cue_id)
            self._bridge._hold_selection(row.id)
            if time_seconds is None and frame is None and index is not None and row.start is not None:
                self._bridge.media_controller.seek(index.first(row.start))
            self._bridge.selectionRequested.emit()

        if time_seconds is not None and index is not None:
            self._bridge.media_controller.seek_seconds(float(time_seconds))
        elif frame is not None and index is not None:
            self._bridge.media_controller.seek(int(frame))

        self._bridge._refresh(False)
        media = self._bridge.media_controller.snapshot()
        return {
            'selected_cue_id': self._bridge.selected or '',
            'position_seconds': float(media.get('positionSeconds', 0.0) or 0.0),
            'displayed_frame': int(media.get('displayedFrame', 0) or 0),
        }

    def _tool_undo_or_redo(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        action = args['action']
        steps = int(args.get('steps', 1))
        redo = action == 'redo'
        completed = 0
        for _ in range(steps):
            stack = self._bridge.history.redo_stack if redo else self._bridge.history.undo_stack
            if not stack:
                break
            self._bridge._history(redo)
            completed += 1
        return {
            'action': action,
            'requested_steps': steps,
            'completed_steps': completed,
            'can_undo': bool(self._bridge.history.undo_stack),
            'can_redo': bool(self._bridge.history.redo_stack),
        }

    def _tool_update_settings(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        p = self._bridge.document.project
        with self._bridge.history.transaction(p, 'MCP 修改工程设置') as draft:
            if 'subtitle_position' in args:
                pos = args['subtitle_position']
                draft.settings['subtitle_position'] = pos
                if pos == 'top' and 'subtitle_alignment' not in args:
                    draft.settings['subtitle_custom_alignment'] = 8
                elif pos == 'bottom' and 'subtitle_alignment' not in args:
                    draft.settings['subtitle_custom_alignment'] = 2
            if 'subtitle_alignment' in args:
                draft.settings['subtitle_custom_alignment'] = int(args['subtitle_alignment'])
                if 'subtitle_position' not in args and int(args['subtitle_alignment']) not in (2, 8):
                    draft.settings['subtitle_position'] = 'custom'
            if 'subtitle_height_percent' in args:
                draft.settings['subtitle_height_percent'] = float(args['subtitle_height_percent'])
            if 'subtitle_horizontal_percent' in args:
                draft.settings['subtitle_horizontal_percent'] = float(args['subtitle_horizontal_percent'])
            if 'font' in args:
                draft.settings['font'] = str(args['font'])
            if 'font_size' in args:
                draft.settings['font_size'] = int(args['font_size'])
            if 'subtitle_preview' in args:
                draft.settings['subtitle_preview'] = bool(args['subtitle_preview'])
            if 'libass_preview' in args:
                draft.settings['libass_preview'] = bool(args['libass_preview'])
            if 'language' in args:
                draft.settings['language'] = str(args['language'])

        if 'stage' in args:
            self._bridge.stage = args['stage']
        self._finish_mutation('已更新工程设置')
        return self._tool_get_settings({})

    def _tool_upsert_style(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        p = self._bridge.document.project
        profiles = project_profiles(p)
        requested_id = (args.get('style_id') or '').strip()
        style_name_val = args['name'].strip()

        target_id = ''
        if requested_id and requested_id in profiles:
            target_id = requested_id
        elif requested_id:
            target_id = requested_id
        else:
            target_id = next((sid for sid, spec in profiles.items() if spec['name'] == style_name_val), '')
            if not target_id:
                target_id = 'style-' + uuid.uuid4().hex

        existing = profiles.get(target_id)
        base_style = deepcopy(existing['style']) if existing else default_style(p)
        for key in ('font', 'size', 'color', 'bold', 'italic'):
            if key in args:
                base_style[key] = args[key]

        ass_ext = deepcopy(existing.get('ass', {})) if existing else {}
        color_key_map = {
            'outline_color': 'outline_colour',
            'back_color': 'back_colour',
            'secondary_color': 'secondary_colour',
        }
        for src_k, dst_k in color_key_map.items():
            if src_k in args:
                ass_ext[dst_k] = _ass_color_from_input(args[src_k])
        for k in (
            'underline', 'strikeout', 'scale_x', 'scale_y', 'spacing', 'angle',
            'border_style', 'outline', 'shadow', 'alignment', 'margin_l', 'margin_r', 'margin_v', 'encoding',
        ):
            if k in args:
                ass_ext[k] = args[k]

        profile_entry: dict[str, Any] = {'name': style_name_val, 'style': base_style}
        if ass_ext:
            profile_entry['ass'] = ass_ext
        profiles[target_id] = profile_entry
        validated = validate_profiles(profiles)
        cur_id = target_id if args.get('set_current') else current_style_id(p)
        save_project_profiles(p, self._bridge.history, validated, cur_id)
        self._finish_mutation(f'已保存样式「{style_name_val}」')
        return {'style_id': target_id, 'profile': validated[target_id], 'current_style_id': cur_id}

    def _tool_set_cue_style_overrides(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        cue_ids: list[str] = list(dict.fromkeys(args['cue_ids']))
        p = self._bridge.document.project
        rows = {m.id: m for m in p.mappings}
        for cid in cue_ids:
            if cid not in rows:
                raise McpToolError('CUE_NOT_FOUND', f'未找到字幕句：{cid}', {'cue_id': cid})
        self._ensure_not_locked(p, cue_ids)

        clear = bool(args.get('clear', False))
        patch = {k: args[k] for k in ('font', 'size', 'color', 'bold', 'italic') if k in args}
        if 'color' in patch:
            patch['color'] = str(patch['color']).upper()

        with self._bridge.history.transaction(p, '批量调整单句样式覆盖') as draft:
            draft_rows = {m.id: m for m in draft.mappings}
            profiles = project_profiles(draft)
            fallback_id = current_style_id(draft)
            for cid in cue_ids:
                row = draft_rows[cid]
                if clear:
                    row.style_overrides = {}
                    row.human_edited = True
                    continue
                if not row.style_id:
                    row.style_id = fallback_id
                merged = dict(row.style_overrides)
                merged.update(patch)
                # Validate merged overrides via styles.validate_overrides
                from lyricsync.styles import validate_overrides
                row.style_overrides = validate_overrides(merged)
                if not row.speaker_style and row.style_id in profiles:
                    row.speaker_style = deepcopy(profiles[row.style_id]['style'])
                row.human_edited = True

        self._finish_mutation(f'已更新 {len(cue_ids)} 句样式参数（可一步撤销）')
        return {'cue_ids': cue_ids, 'cleared': clear, 'applied_overrides': patch}

    def _tool_set_cue_ass_effects(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        cue_ids: list[str] = list(dict.fromkeys(args['cue_ids']))
        p = self._bridge.document.project
        rows = {m.id: m for m in p.mappings}
        for cid in cue_ids:
            if cid not in rows:
                raise McpToolError('CUE_NOT_FOUND', f'未找到字幕句：{cid}', {'cue_id': cid})
        self._ensure_not_locked(p, cue_ids)

        clear = bool(args.get('clear', False))
        with self._bridge.history.transaction(p, '设置 ASS 特效参数') as draft:
            effects_map = dict(draft.settings.get('cue_ass_effects') or {})
            for cid in cue_ids:
                if clear:
                    effects_map.pop(cid, None)
                    continue
                entry = dict(effects_map.get(cid) or {})
                if 'prefix_tags' in args:
                    tags = str(args['prefix_tags'])
                    if '\r' in tags or '\n' in tags:
                        raise ValueError('ASS 特效标签不能包含换行符。')
                    entry['prefix_tags'] = tags
                if 'layer' in args:
                    entry['layer'] = int(args['layer'])
                if 'effect' in args:
                    eff = str(args['effect'])
                    if any(c in eff for c in (',', '\r', '\n')):
                        raise ValueError('effect 字段不能包含逗号或换行符。')
                    entry['effect'] = eff
                if 'offset_x' in args:
                    entry['offset_x'] = round(float(args['offset_x']), 2)
                if 'offset_y' in args:
                    entry['offset_y'] = round(float(args['offset_y']), 2)
                effects_map[cid] = entry
            draft.settings['cue_ass_effects'] = effects_map

        self._finish_mutation(f'已{"清除" if clear else "更新"} {len(cue_ids)} 句 ASS 特效（可一步撤销）')
        return {'cue_ids': cue_ids, 'cleared': clear}

    def _tool_run_app_command(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        cmd_name = args['command']
        if cmd_name not in _ALLOWED_APP_COMMANDS:
            raise McpToolError(
                'COMMAND_NOT_ALLOWED',
                f'指令 {cmd_name!r} 未列入 MCP 安全白名单。',
                {'allowed': sorted(_ALLOWED_APP_COMMANDS)},
            )
        payload = args.get('payload') or {}
        if not isinstance(payload, dict):
            raise McpToolError('INVALID_ARGUMENTS', 'payload 必须为对象。')
        prev_error = self._bridge._error_text
        self._bridge.command(cmd_name, payload)
        if self._bridge._error_text and self._bridge._error_text != prev_error:
            raise McpToolError('COMMAND_FAILED', self._bridge._error_text)
        return {'ok': True, 'command': cmd_name}

    def _tool_execute_python(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        if self._config.read_only:
            raise McpToolError('READ_ONLY_MODE', '当前为只读模式，禁止执行高级脚本。')
        if not self._config.allow_python_exec:
            raise McpToolError('PYTHON_EXEC_DISABLED', '未开启「允许高级脚本执行」，已拒绝执行 Python。')
        if not self._config.auth_token:
            raise McpToolError('AUTH_TOKEN_REQUIRED', '使用高级脚本接口前必须先设置非空访问令牌。')

        code = args['code']
        history_label = args.get('history_label') or 'MCP 高级脚本执行'
        p = self._bridge.document.project
        self._bridge.history.push(p, history_label)

        stdout_buf = io.StringIO()
        ns: dict[str, Any] = {
            'bridge': self._bridge,
            'project': self._bridge.document.project,
            'Editor': Editor,
            'History': History,
            'result': None,
        }
        try:
            compiled = compile(code, '<mcp_execute_python>', 'exec')
            with contextlib.redirect_stdout(stdout_buf):
                exec(compiled, ns)
        except Exception as exc:
            # Roll back partially mutated project state on failure via the safety snapshot.
            with contextlib.suppress(Exception):
                restored, _ = self._bridge.history.restore(
                    self._bridge.document.project,
                    False,
                    validator=self._bridge.document.validate_project,
                )
                self._bridge._adopt_project(restored)
                if self._bridge.history.redo_stack:
                    self._bridge.history.redo_stack.pop()
                self._bridge._refresh()
            raise McpToolError('PYTHON_EXEC_ERROR', f'{type(exc).__name__}: {exc}', {'stdout': stdout_buf.getvalue()}) from exc

        self._finish_mutation(f'{history_label}（可一步撤销）')
        raw_res = ns.get('result')
        try:
            json.dumps(raw_res, ensure_ascii=False, allow_nan=False)
            safe_res = raw_res
        except (TypeError, ValueError):
            safe_res = repr(raw_res)
        return {
            'ok': True,
            'history_label': history_label,
            'stdout': stdout_buf.getvalue(),
            'result': safe_res,
        }

    # ------------------------------------------------------------------
    # v0.5.2 ASS FX Studio & SVG-to-\p1 tools (4)
    # ------------------------------------------------------------------
    def _tool_list_fx_presets(self, args: dict[str, Any]) -> dict[str, Any]:
        from . import fx_studio_helper
        category = str(args.get('category', 'all') or 'all')
        presets = fx_studio_helper.get_fx_presets(category) if category != 'svg' else []
        svg_presets = fx_studio_helper.get_svg_presets() if category in ('all', 'svg') else []
        return {
            'category': category,
            'fx_presets': presets,
            'svg_presets': svg_presets,
        }

    def _tool_duplicate_cues_as_layer(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        p = self._bridge.document.project
        cue_ids = [self._get_row(p, cid).id for cid in dict.fromkeys(args['cue_ids'])]
        self._ensure_not_locked(p, cue_ids)
        before_ids = {m.id for m in p.mappings}
        self._bridge._ass_duplicate_layer({
            'ids': cue_ids,
            'targetLayer': args.get('target_layer', 0),
            'topLayer': args.get('top_layer', 1),
            'offsetX': args.get('offset_x', 0.0),
            'offsetY': args.get('offset_y', 0.0),
            'prefixTags': args.get('prefix_tags', ''),
            'effect': args.get('effect', ''),
            'selectNew': args.get('select_new', True),
        })
        created_ids = [m.id for m in self._bridge.document.project.mappings if m.id not in before_ids]
        return {'source_cue_ids': cue_ids, 'created_cue_ids': created_ids}

    def _tool_apply_ass_fx(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        p = self._bridge.document.project
        category = str(args['category'])
        scope = str(args.get('scope', 'selected') or 'selected')
        if scope == 'cue_ids':
            raw_ids = args.get('cue_ids') or []
            if not raw_ids:
                raise McpToolError('INVALID_ARGUMENTS', 'scope 为 cue_ids 时必须提供 cue_ids。')
            ids = [self._get_row(p, cid).id for cid in dict.fromkeys(raw_ids)]
            self._ensure_not_locked(p, ids)
        elif scope == 'selected':
            raw_ids = [cid for cid in (args.get('cue_ids') or []) if cid]
            if raw_ids:
                ids = [self._get_row(p, cid).id for cid in dict.fromkeys(raw_ids)]
            else:
                selected_list = [m.id for m in p.mappings if m.id in self._bridge._multi_selected] or ([self._bridge.selected] if self._bridge.selected else [])
                if not selected_list:
                    raise McpToolError('NO_SELECTION', '当前没有选中的字幕句，请提供 cue_ids 或先选中句子。')
                ids = selected_list
            self._ensure_not_locked(p, ids)
        else:
            ids = None

        if category == 'clear_glow':
            before = {m.id for m in p.mappings}
            self._bridge._ass_clear_glow({'scope': scope, 'ids': ids})
            removed = sorted(before - {m.id for m in self._bridge.document.project.mappings})
            return {'category': category, 'removed_glow_ids': removed}
        if category == 'preset':
            self._bridge._ass_apply_preset({'presetId': args.get('preset_id', ''), 'scope': scope, 'ids': ids})
            return {'category': category, 'preset_id': args.get('preset_id', ''), 'scope': scope}
        if category == 'glow':
            self._bridge._ass_apply_glow({
                'scope': scope,
                'ids': ids,
                'blur': args.get('blur', 6.0),
                'bord': args.get('bord', 5.0),
                'glowColor': args.get('glow_color', '#B58CFF'),
                'glowAlpha': args.get('glow_alpha', 64),
                'offsetX': args.get('offset_x', 0.0),
                'offsetY': args.get('offset_y', 0.0),
            })
            return {'category': category, 'scope': scope, 'cue_ids': ids or []}
        if category == 'grad':
            self._bridge._ass_apply_gradient({
                'ids': ids,
                'startColor': args.get('start_color', '#FF9EC4'),
                'endColor': args.get('end_color', '#B58CFF'),
                'mode': args.get('grad_mode', 'char_1c'),
            })
            return {'category': category, 'cue_ids': ids or []}
        if category == 'fad':
            self._bridge._ass_apply_fade({
                'ids': ids,
                'fadeInMs': args.get('fade_in_ms', 200),
                'fadeOutMs': args.get('fade_out_ms', 200),
            })
            return {'category': category, 'cue_ids': ids or []}
        if category == 'trans':
            tr_map = {
                'pos_x': 'posX', 'pos_y': 'posY',
                'move_x1': 'moveX1', 'move_y1': 'moveY1', 'move_x2': 'moveX2', 'move_y2': 'moveY2',
                'org_x': 'orgX', 'org_y': 'orgY',
                'frx': 'frx', 'fry': 'fry', 'frz': 'frz',
                'fax': 'fax', 'fay': 'fay', 'fscx': 'fscx', 'fscy': 'fscy',
            }
            payload: dict[str, Any] = {'ids': ids}
            for src_k, dst_k in tr_map.items():
                if src_k in args:
                    payload[dst_k] = args[src_k]
            self._bridge._ass_apply_transform(payload)
            return {'category': category, 'cue_ids': ids or []}
        if category == 'clip':
            self._bridge._ass_apply_clip({
                'ids': ids,
                'x1': args.get('clip_x1', 240.0),
                'y1': args.get('clip_y1', 680.0),
                'x2': args.get('clip_x2', 1680.0),
                'y2': args.get('clip_y2', 1020.0),
                'inverse': bool(args.get('clip_inverse', False)),
            })
            return {'category': category, 'cue_ids': ids or []}
        raise McpToolError('INVALID_ARGUMENTS', f'不支持的特效分类：{category}')

    def _tool_insert_svg_vector_cue(self, args: dict[str, Any]) -> dict[str, Any]:
        self._require_editable()
        p = self._bridge.document.project
        if args.get('cue_id'):
            row = self._get_row(p, args['cue_id'])
            self._ensure_not_locked(p, [row.id])
        before_ids = {m.id for m in p.mappings}
        self._bridge._ass_insert_svg({
            'svgText': args.get('svg_text', ''),
            'svgPreset': args.get('svg_preset', ''),
            'cueId': args.get('cue_id'),
            'afterCueId': args.get('after_cue_id'),
            'start': args.get('start'),
            'end': args.get('end'),
            'targetX': args.get('target_x', 960.0),
            'targetY': args.get('target_y', 540.0),
            'maxWidth': args.get('max_width', 320.0),
            'maxHeight': args.get('max_height', 320.0),
            'primaryColor': args.get('primary_color'),
            'outlineColor': args.get('outline_color'),
            'bord': args.get('bord', 0.0),
            'blur': args.get('blur', 0.0),
            'layer': args.get('layer', 0),
        })
        created = [m.id for m in self._bridge.document.project.mappings if m.id not in before_ids]
        target_id = args.get('cue_id') or (created[0] if created else '')
        return {'cue_id': target_id, 'created': bool(created)}

    # ------------------------------------------------------------------
    # v0.6.0 Layer Groups & FFmpeg+libass Hardware Hardsub Tools (3)
    # ------------------------------------------------------------------
    def _tool_list_layer_groups(self, args: dict[str, Any]) -> dict[str, Any]:
        from lyricsync.layer_groups import list_project_layer_groups
        p = self._bridge._display_project()
        include_singletons = bool(args.get('include_singletons', False))
        return list_project_layer_groups(p, include_singletons=include_singletons)

    def _tool_probe_video_encoders(self, args: dict[str, Any]) -> dict[str, Any]:
        from lyricsync.hardsub_burn import probe_video_encoders
        codec_family = str(args.get('codec_family', 'h264') or 'h264')
        force_refresh = bool(args.get('force_refresh', False))
        return probe_video_encoders(codec_family=codec_family, force_refresh=force_refresh)

    def _prepare_hardsub_export(self, args: dict[str, Any]) -> dict[str, Any]:
        p = self._bridge.document.project
        video_path = str(args.get('video_path') or p.inputs.get('video') or '').strip()
        if not video_path:
            raise McpToolError('NO_VIDEO', '当前工程未绑定源视频且未传入 video_path，无法压制硬字幕视频。')
        output_path = str(args.get('output_path') or '').strip()
        if not output_path:
            raise McpToolError('INVALID_ARGUMENTS', '缺少输出视频路径 output_path。')
        try:
            output_path = self._bridge._protect_artifact_output(output_path)
        except ValueError as exc:
            raise McpToolError('PROTECTED_PATH', str(exc)) from exc
        container = str(args.get('container', 'mp4') or 'mp4')
        encoder = str(args.get('encoder', 'auto') or 'auto')
        codec_family = str(args.get('codec_family', 'h264') or 'h264')
        quality = str(args.get('quality', 'balanced') or 'balanced')
        audio_mode = str(args.get('audio_mode', 'auto') or 'auto')
        draft = bool(args.get('draft', False))
        skip_missing = bool(args.get('skip_missing_times', False))
        if not draft:
            from lyricsync.export import ready_for_final_export
            unconfirmed = sum(1 for m in p.mappings if not m.ignored and not ready_for_final_export(p, m))
            if unconfirmed > 0:
                raise McpToolError('PROJECT_NOT_CONFIRMED', f'还有 {unconfirmed} 句尚未确认；如需导出草稿压制视频请传 draft=true。')
        builder = getattr(self._bridge, '_build_karaoke_width_measurer', None)
        project_copy = deepcopy(p)
        measure_width = builder(project_copy) if callable(builder) else None
        return {
            'project': project_copy,
            'video_path': video_path,
            'output_path': output_path,
            'frame_index': self._bridge.media_controller.index,
            'container': container,
            'encoder': encoder,
            'codec_family': codec_family,
            'quality': quality,
            'audio_mode': audio_mode,
            'draft': draft,
            'skip_missing': skip_missing,
            'measure_width': measure_width,
        }

    def _tool_export_hardsub_video(self, args: dict[str, Any]) -> dict[str, Any]:
        from lyricsync.hardsub_burn import HardsubCancelledError, burn_hardsub_video
        prep = self._prepare_hardsub_export(args)
        try:
            return burn_hardsub_video(
                prep['project'],
                video_path=prep['video_path'],
                output_path=prep['output_path'],
                frame_index=prep['frame_index'],
                container=prep['container'],
                encoder=prep['encoder'],
                codec_family=prep['codec_family'],
                quality=prep['quality'],
                audio_mode=prep['audio_mode'],
                include_draft=prep['draft'],
                skip_missing_times=prep['skip_missing'],
                cancel_event=self._stop_event,
                measure_width=prep['measure_width'],
            )
        except (ValueError, FileNotFoundError, FileExistsError, RuntimeError, HardsubCancelledError) as exc:
            raise McpToolError('HARDSUB_FAILED', str(exc)) from exc

    _ALL_HANDLERS = {
        'lyria_get_project_summary': _tool_get_project_summary,
        'lyria_list_cues': _tool_list_cues,
        'lyria_get_cue': _tool_get_cue,
        'lyria_search_cues': _tool_search_cues,
        'lyria_check_issues': _tool_check_issues,
        'lyria_list_speakers_and_styles': _tool_list_speakers_and_styles,
        'lyria_get_playback_state': _tool_get_playback_state,
        'lyria_get_history_summary': _tool_get_history_summary,
        'lyria_preview_export': _tool_preview_export,
        'lyria_get_settings': _tool_get_settings,
        'lyria_update_cue_text': _tool_update_cue_text,
        'lyria_update_cue_time': _tool_update_cue_time,
        'lyria_batch_update_cues': _tool_batch_update_cues,
        'lyria_confirm_cues': _tool_confirm_cues,
        'lyria_set_cue_lock': _tool_set_cue_lock,
        'lyria_assign_speaker_or_style': _tool_assign_speaker_or_style,
        'lyria_add_cue': _tool_add_cue,
        'lyria_split_or_merge_cues': _tool_split_or_merge_cues,
        'lyria_seek_and_select': _tool_seek_and_select,
        'lyria_undo_or_redo': _tool_undo_or_redo,
        'lyria_update_settings': _tool_update_settings,
        'lyria_upsert_style': _tool_upsert_style,
        'lyria_set_cue_style_overrides': _tool_set_cue_style_overrides,
        'lyria_set_cue_ass_effects': _tool_set_cue_ass_effects,
        'lyria_run_app_command': _tool_run_app_command,
        'lyria_execute_python': _tool_execute_python,
        'lyria_list_fx_presets': _tool_list_fx_presets,
        'lyria_duplicate_cues_as_layer': _tool_duplicate_cues_as_layer,
        'lyria_apply_ass_fx': _tool_apply_ass_fx,
        'lyria_insert_svg_vector_cue': _tool_insert_svg_vector_cue,
        'lyria_list_layer_groups': _tool_list_layer_groups,
        'lyria_probe_video_encoders': _tool_probe_video_encoders,
        'lyria_export_hardsub_video': _tool_export_hardsub_video,
    }
    _HANDLERS = (lambda _all=_ALL_HANDLERS: {spec.name: _all[spec.name] for spec in TOOL_SPECS if spec.name in _all})()


assert len(McpBridgeController._HANDLERS) == len(TOOL_SPECS)
