"""Acceptance tests against real loopback HTTP sockets with an injected dispatcher."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
import threading
import time
from typing import NamedTuple
from unittest.mock import Mock
from urllib.parse import urlsplit

import pytest

from lyricsync.mcp_protocol import McpToolError, get_tool_spec, validate_tool_arguments
from lyricsync.mcp_server import LyriaMcpServer, McpServerConfig


class Example(NamedTuple):
    required: str
    optional: str
    arguments: dict
    defaults: dict


READ_TOOLS = {
    "lyria_get_project_summary": Example("", "", {}, {}),
    "lyria_list_cues": Example(
        "", "offset limit filter speaker_id collapse_fx_layers", {},
        {"offset": 0, "limit": 50, "filter": "all", "collapse_fx_layers": False},
    ),
    "lyria_get_cue": Example("cue_id", "", {"cue_id": "m1"}, {}),
    "lyria_search_cues": Example("", "query regex time_from time_to limit", {"time_from": 0}, {"regex": False, "limit": 30}),
    "lyria_check_issues": Example("", "max_chars_per_line min_duration max_duration", {},
                                  {"max_chars_per_line": 28, "min_duration": 0.3, "max_duration": 12.0}),
    "lyria_list_speakers_and_styles": Example("", "", {}, {}),
    "lyria_get_playback_state": Example("", "", {}, {}),
    "lyria_get_history_summary": Example("", "limit", {}, {"limit": 20}),
    "lyria_preview_export": Example("format", "bilingual include_draft max_lines", {"format": "ass"},
                                    {"bilingual": True, "include_draft": False, "max_lines": 80}),
    "lyria_get_settings": Example("", "", {}, {}),
}
WRITE_TOOLS = {
    "lyria_update_cue_text": Example("cue_id text", "clear_override", {"cue_id": "m1", "text": ""}, {"clear_override": False}),
    "lyria_update_cue_time": Example("cue_id", "start end start_frame end_frame clear_timing", {"cue_id": "m1", "end": 4}, {"clear_timing": False}),
    "lyria_batch_update_cues": Example("edits", "history_label", {"edits": [{"cue_id": "m1", "confirmed": False}]},
                                      {"history_label": "AI 批量修改字幕"}),
    "lyria_confirm_cues": Example("cue_ids", "confirmed", {"cue_ids": ["m1"]}, {"confirmed": True}),
    "lyria_set_cue_lock": Example("cue_ids locked", "", {"cue_ids": ["m1"], "locked": True}, {}),
    "lyria_assign_speaker_or_style": Example("cue_ids", "speaker_id style_name", {"cue_ids": ["m1"], "speaker_id": ""}, {}),
    "lyria_add_cue": Example("", "after_cue_id text start end start_frame end_frame speaker_id style_name", {}, {"text": ""}),
    "lyria_split_or_merge_cues": Example("action cue_ids", "split_time split_char_index", {"action": "split", "cue_ids": ["m1"]}, {}),
    "lyria_seek_and_select": Example("", "cue_id time_seconds frame", {"frame": 0}, {}),
    "lyria_undo_or_redo": Example("action", "steps", {"action": "undo"}, {"steps": 1}),
    "lyria_update_settings": Example(
        "", "subtitle_position subtitle_alignment subtitle_height_percent subtitle_horizontal_percent font font_size subtitle_preview libass_preview language stage",
        {"subtitle_position": "top"}, {},
    ),
    "lyria_upsert_style": Example(
        "name",
        "style_id font size color bold italic outline_color back_color secondary_color underline strikeout scale_x scale_y spacing angle border_style outline shadow alignment margin_l margin_r margin_v encoding set_current",
        {"name": "主样式"}, {"set_current": False},
    ),
    "lyria_set_cue_style_overrides": Example(
        "cue_ids", "font size color bold italic clear",
        {"cue_ids": ["m1"], "font": "Arial"}, {"clear": False},
    ),
    "lyria_set_cue_ass_effects": Example(
        "cue_ids", "prefix_tags layer effect clear offset_x offset_y",
        {"cue_ids": ["m1"], "prefix_tags": "{\\fad(100,100)}"}, {"clear": False},
    ),
    "lyria_run_app_command": Example("command", "payload", {"command": "stage.set"}, {}),
    "lyria_execute_python": Example("code", "history_label", {"code": "1 + 1"}, {"history_label": "MCP 高级脚本执行"}),
}
NEW_TOOLS = (
    "lyria_list_fx_presets", "lyria_duplicate_cues_as_layer",
    "lyria_apply_ass_fx", "lyria_insert_svg_vector_cue",
)
READ_TOOLS.update({
    NEW_TOOLS[0]: Example("", "category", {}, {"category": "all"}),
})
WRITE_TOOLS.update({
    NEW_TOOLS[1]: Example(
        "cue_ids", "target_layer top_layer offset_x offset_y prefix_tags effect select_new",
        {"cue_ids": ["m1"]},
        {"target_layer": 0, "top_layer": 1, "offset_x": 0, "offset_y": 0, "select_new": True},
    ),
    NEW_TOOLS[2]: Example(
        "category",
        "scope cue_ids preset_id blur bord glow_color glow_alpha offset_x offset_y start_color end_color "
        "grad_mode fade_in_ms fade_out_ms pos_x pos_y move_x1 move_y1 move_x2 move_y2 org_x org_y "
        "frx fry frz fax fay fscx fscy clip_x1 clip_y1 clip_x2 clip_y2 clip_inverse",
        {"category": "fad", "fade_in_ms": 250}, {"scope": "selected"},
    ),
    NEW_TOOLS[3]: Example(
        "", "svg_text svg_preset cue_id after_cue_id start end target_x target_y max_width max_height "
        "primary_color outline_color bord blur layer",
        {"svg_preset": "star"},
        {"target_x": 960, "target_y": 540, "max_width": 320, "max_height": 320,
         "bord": 0, "blur": 0, "layer": 0},
    ),
})
V060_TOOLS = (
    "lyria_list_layer_groups", "lyria_probe_video_encoders", "lyria_export_hardsub_video",
)
READ_TOOLS.update({
    V060_TOOLS[0]: Example("", "include_singletons", {}, {"include_singletons": False}),
    V060_TOOLS[1]: Example("", "codec_family force_refresh", {}, {"codec_family": "h264", "force_refresh": False}),
})
WRITE_TOOLS[V060_TOOLS[2]] = Example(
    "output_path", "video_path container encoder codec_family quality audio_mode draft skip_missing_times",
    {"output_path": "export.mp4"},
    {"container": "mp4", "encoder": "auto", "codec_family": "h264", "quality": "balanced",
     "audio_mode": "auto", "draft": False, "skip_missing_times": False},
)
ALL_TOOLS = {**READ_TOOLS, **WRITE_TOOLS}
DESTRUCTIVE = {"lyria_split_or_merge_cues", "lyria_undo_or_redo", "lyria_execute_python"}


def echo(name, arguments):
    return {"tool": name, "arguments": arguments, "摘要": "当前工程"}


@pytest.fixture
def start_server():
    servers = []

    def start(dispatcher=echo, **options):
        config = McpServerConfig(**{"port": 0, **options})
        server = LyriaMcpServer(config, dispatcher)
        servers.append(server)
        server.start()
        return server

    yield start
    for server in reversed(servers):
        server.stop()


def request(endpoint, method="POST", path=None, *, body=None, headers=None, wire_headers=None):
    uri = urlsplit(endpoint)
    target = uri.path if path is None else path
    with closing(HTTPConnection(uri.hostname, uri.port, timeout=5)) as conn:
        if wire_headers is None:
            conn.request(method, target, body=body, headers={} if headers is None else headers)
        else:
            # http.client normally inserts Host and Content-Length, including when testing missing headers.
            conn.putrequest(method, target, skip_host=True, skip_accept_encoding=True)
            for name, value in wire_headers:
                conn.putheader(name, value)
            conn.endheaders(body)
        with conn.getresponse() as response:
            assert response.getheader("Access-Control-Allow-Origin") != "*"
            return response.status, dict(response.getheaders()), response.read()


def post(endpoint, message, headers=None):
    raw = json.dumps(message, ensure_ascii=False, allow_nan=False).encode("utf-8")
    status, _, body = request(endpoint, body=raw, headers={"Content-Type": "application/json", **(headers or {})})
    return status, json.loads(body) if body else None


def rpc(endpoint, method, params=None, *, request_id=1, headers=None):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    status, reply = post(endpoint, message, headers)
    assert status == 200
    assert set(reply) == {"jsonrpc", "id", "result"}
    assert reply["jsonrpc"] == "2.0" and reply["id"] == request_id
    return reply["result"]


def call(endpoint, name, arguments, **kwargs):
    return rpc(endpoint, "tools/call", {"name": name, "arguments": arguments}, **kwargs)


def assert_success(result, expected):
    assert set(result) == {"isError", "structuredContent", "content"}
    assert result["isError"] is False and result["structuredContent"] == expected
    assert result["content"] == [
        {"type": "text", "text": json.dumps(result["structuredContent"], ensure_ascii=False)}
    ]


def assert_tool_error(result, code):
    assert result["isError"] is True
    info = result["structuredContent"]
    assert set(info) == {"code", "message", "details"}
    assert info["code"] == code and isinstance(info["message"], str) and info["message"]
    assert result["content"] == [{"type": "text", "text": f"{code}: {info['message']}"}]
    return info


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "", "example.org", "::", "127.0.0.2"])
def test_reject_non_contract_bind_address(host):
    with pytest.raises(ValueError):
        McpServerConfig(host=host)


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_lifecycle_ephemeral_port_and_exclusive_bind(host):
    server = LyriaMcpServer(McpServerConfig(host=host, port=0), echo)
    assert not server.is_running and server.bound_port == 0
    server.stop()
    try:
        bound_host, port = server.start()
        assert bound_host == host and port == server.bound_port > 0
        assert server.start() == (host, port) and server.is_running
        display_host = "[::1]" if host == "::1" else host
        assert server.endpoint_url == f"http://{display_host}:{port}/mcp"
        assert rpc(server.endpoint_url, "ping") == {}
        replacement = LyriaMcpServer(McpServerConfig(host=host, port=port), echo)
        try:
            with pytest.raises(OSError):
                replacement.start()
            server.stop()
            server.stop()
            assert not server.is_running and server.bound_port == 0
            assert replacement.start() == (host, port)
            assert rpc(replacement.endpoint_url, "ping") == {}
        finally:
            replacement.stop()
        server.start()
        assert rpc(server.endpoint_url, "ping") == {}
    finally:
        server.stop()


def test_stop_releases_listening_port_with_an_idle_client(start_server):
    server = start_server()
    port = server.bound_port
    with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as client:
        client.request("GET", "/health")
        with client.getresponse() as response:
            assert json.loads(response.read())["ok"]
        server.stop()
        replacement = start_server(port=port)
        assert rpc(replacement.endpoint_url, "ping") == {}


def test_health_and_handshake(start_server):
    server = start_server(auth_token="private-value")
    url = server.endpoint_url
    status, headers, raw = request(url, "GET", "/health")
    assert status == 200 and headers["Content-Type"] == "application/json; charset=utf-8"
    assert b"private-value" not in raw
    assert json.loads(raw) == {
        "ok": True, "server": "lyria-studio-mcp", "version": "0.6.4",
        "protocolVersion": "2025-03-26", "read_only": True, "auth_required": True,
    }
    auth = {"Authorization": "Bearer private-value"}
    init = {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}
    assert rpc(url, "initialize", init, headers=auth) == {
        "protocolVersion": "2025-03-26", "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": {"name": "lyria-studio", "version": "0.6.4"},
    }
    for name in ("notifications/initialized", "notifications/example", "ping"):
        raw = json.dumps({"jsonrpc": "2.0", "method": name}).encode()
        status, headers, body = request(url, body=raw, headers=auth)
        assert (status, headers["Content-Length"], body) == (202, "0", b"")
    assert rpc(url, "ping", request_id="client-7", headers=auth) == {}
    assert rpc(url, "ping", request_id=None, headers=auth) == {}
    for method in ("GET", "DELETE"):
        assert request(url, method)[0] == 401
        status, headers, _ = request(url, method, headers=auth)
        assert (status, headers["Allow"]) == (405, "POST")


def check_schema_fields(schema):
    kind = schema["type"]
    assert kind in {"object", "array", "string", "boolean", "integer", "number"}
    if kind == "object":
        if "properties" in schema:
            assert schema["additionalProperties"] is False
            assert isinstance(schema["properties"], dict) and isinstance(schema["required"], list)
            assert len(schema["required"]) == len(set(schema["required"]))
            assert set(schema["required"]) <= schema["properties"].keys()
            for field in schema["properties"].values():
                check_schema_fields(field)
    elif kind == "array":
        assert 1 <= schema["minItems"] <= schema["maxItems"]
        check_schema_fields(schema["items"])
    elif "enum" in schema:
        choices = schema["enum"]
        assert choices and len(choices) == len(set(choices)) and all(isinstance(choice, str) for choice in choices)
        assert "default" not in schema or schema["default"] in choices
    elif kind in ("integer", "number"):
        minimum = schema["minimum"]
        if "maximum" in schema:
            assert schema["maximum"] >= minimum
        if "default" in schema:
            assert minimum <= schema["default"] <= schema.get("maximum", float("inf"))


def test_tools_list_exact_catalogue_schemas_and_hints(start_server):
    tools = rpc(start_server().endpoint_url, "tools/list")["tools"]
    assert len(tools) == 33 and {tool["name"] for tool in tools} == set(ALL_TOOLS)
    assert tuple(tool["name"] for tool in tools[-7:]) == NEW_TOOLS + V060_TOOLS
    for tool in tools:
        name = tool["name"]
        assert set(tool) == {"name", "description", "inputSchema", "annotations"}
        assert any("\u4e00" <= c <= "\u9fff" for c in tool["description"])
        assert tool["annotations"] == {
            "readOnlyHint": name in READ_TOOLS, "destructiveHint": name in DESTRUCTIVE,
            "openWorldHint": False, "idempotentHint": False,
        }
        schema = tool["inputSchema"]
        check_schema_fields(schema)
        example = ALL_TOOLS[name]
        assert set(schema["required"]) == set(example.required.split())
        assert set(schema["properties"]) == set(example.required.split() + example.optional.split())
        defaults = {k: field["default"] for k, field in schema["properties"].items() if "default" in field}
        assert defaults == example.defaults


def test_v060_catalogue_enum_contract():
    listing = get_tool_spec("lyria_list_cues").input_schema["properties"]
    assert listing["collapse_fx_layers"] == {"type": "boolean", "default": False}
    grouping = get_tool_spec(V060_TOOLS[0]).input_schema["properties"]
    assert grouping["include_singletons"] == {"type": "boolean", "default": False}
    probe = get_tool_spec(V060_TOOLS[1]).input_schema["properties"]
    assert probe["codec_family"]["enum"] == ["h264", "hevc"]
    export = get_tool_spec(V060_TOOLS[2]).input_schema["properties"]
    assert export["container"]["enum"] == ["mp4", "mkv"]
    assert export["encoder"]["enum"] == [
        "auto", "h264_nvenc", "hevc_nvenc", "h264_amf", "hevc_amf",
        "h264_qsv", "hevc_qsv", "libx264", "libx265",
    ]
    assert export["quality"]["enum"] == ["high", "balanced", "compact"]
    assert export["audio_mode"]["enum"] == ["auto", "copy", "aac", "none"]


def test_default_gateway_passes_all_reads_and_blocks_all_writes(start_server):
    dispatcher = Mock(side_effect=echo)
    url = start_server(dispatcher).endpoint_url
    for name, example in READ_TOOLS.items():
        result = call(url, name, example.arguments)
        assert_success(result, echo(name, {**example.defaults, **example.arguments}))
    assert dispatcher.call_count == len(READ_TOOLS)
    dispatcher.reset_mock()
    for name, example in WRITE_TOOLS.items():
        assert_tool_error(call(url, name, example.arguments), "READ_ONLY_MODE")
    assert_tool_error(call(url, "lyria_update_cue_text", {"bad": True}), "READ_ONLY_MODE")
    assert_tool_error(call(url, "unknown_tool", {}), "UNKNOWN_TOOL")
    dispatcher.assert_not_called()


def test_all_writes_forward_normalized_arguments(start_server):
    dispatcher = Mock(side_effect=echo)
    server = start_server(dispatcher, read_only=False)
    url = server.endpoint_url
    for name, example in WRITE_TOOLS.items():
        expected = {**example.defaults, **example.arguments}
        if name == "lyria_execute_python":
            assert_tool_error(call(url, name, example.arguments), "PYTHON_EXEC_DISABLED")
            server.update_runtime_policy(allow_python_exec=True)
            assert_tool_error(call(url, name, example.arguments), "AUTH_TOKEN_REQUIRED")
            server.update_runtime_policy(auth_token="py-tok")
            res = call(url, name, example.arguments, headers={"Authorization": "Bearer py-tok"})
            assert_success(res, echo(name, expected))
            server.update_runtime_policy(allow_python_exec=False, auth_token="")
            continue
        assert_success(call(url, name, example.arguments), echo(name, expected))
        dispatcher.assert_called_with(name, expected)
    assert dispatcher.call_count == len(WRITE_TOOLS)


def test_hot_policy_and_token_rotation(start_server):
    dispatcher = Mock(side_effect=echo)
    server = start_server(dispatcher)
    url = server.endpoint_url
    server.update_runtime_policy(read_only=False, auth_token="secret123")
    message = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "lyria_add_cue"}}
    # Probe the pre-body rejection using HTTP's intended handshake. In a
    # normal two-write POST on Windows the server can close on the headers
    # while the client is still sending the body, resetting even a valid 401.
    def assert_rejected(headers):
        fields = [("Host", "localhost"), ("Content-Type", "application/json"),
                  ("Content-Length", str(len(json.dumps(message).encode("utf-8")))),
                  ("Expect", "100-continue"), *headers.items()]
        status, response_headers, body = request(url, wire_headers=fields)
        assert status == 401 and response_headers["WWW-Authenticate"] == "Bearer"
        error = json.loads(body)
        assert error.get("error") and "secret123" not in str(error) and "rotated" not in str(error)

    for header in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic secret123"}):
        assert_rejected(header)
    dispatcher.assert_not_called()
    assert json.loads(request(url, "GET", "/health")[2])["read_only"] is False
    auth = {"Authorization": "Bearer secret123"}
    assert_success(post(url, message, auth)[1]["result"], echo("lyria_add_cue", {"text": ""}))
    server.update_runtime_policy(auth_token="rotated")
    assert_rejected(auth)
    assert post(url, message, {"Authorization": "Bearer rotated"})[1]["result"]["isError"] is False
    server.update_runtime_policy(read_only=True, auth_token="")
    assert_tool_error(post(url, message)[1]["result"], "READ_ONLY_MODE")
    assert dispatcher.call_count == 2
    assert server.is_running and server.endpoint_url == url


def test_host_allowlist_and_rejections_on_all_routes(start_server):
    server = start_server()
    url, port = server.endpoint_url, server.bound_port
    for host in ("LOCALHost", "127.0.0.1", "[::1]", f"localhost:{port}", f"[::1]:{port}", f"127.0.0.1:{port}"):
        assert request(url, "GET", "/health", headers={"Host": host})[0] == 200
    for host in ("evil.example:18765", "localhost.evil.example", f"localhost:{port + 1}", "::1", "localhost:", ""):
        for method, path in (("POST", "/mcp"), ("GET", "/health"), ("DELETE", "/mcp")):
            status, _, body = request(url, method, path, headers={"Host": host})
            assert status == 403 and json.loads(body)["error"]
    for fields in ([], [("Host", "localhost"), ("Host", "127.0.0.1")]):
        assert request(url, "GET", "/health", wire_headers=fields)[0] == 403


def test_bounded_http_body_and_length_framing(start_server):
    ping = b'{"jsonrpc":"2.0","method":"ping","id":1}'
    url = start_server(max_body_bytes=len(ping)).endpoint_url
    assert json.loads(request(url, body=ping)[2])["result"] == {}
    assert request(url, body=ping + b" ")[0] == 413
    for fields in ([], [("Content-Length", "-1")], [("Content-Length", "bad")],
                   [("Content-Length", "+1")], [("Content-Length", "99999999999")],
                   [("Content-Length", "0"), ("Content-Length", "0")],
                   [("Transfer-Encoding", "chunked"), ("Content-Length", "0")]):
        # No payload is sent: rejection must precede reading the advertised length.
        status, _, body = request(url, wire_headers=[("Host", "localhost"), *fields])
        assert status == 413 and json.loads(body)["error"]


def test_multichunk_utf8_upload(start_server):
    text = "字幕" * 18000

    def dispatcher(name, arguments):
        assert arguments["text"] == text
        return {"characters": len(arguments["text"])}

    url = start_server(dispatcher, read_only=False).endpoint_url
    result = call(url, "lyria_update_cue_text", {"cue_id": "m1", "text": text})
    assert_success(result, {"characters": len(text)})


@pytest.mark.parametrize("raw", [b"{", b"\xff", b'{"a":NaN}', b'{"a":Infinity}'])
def test_strict_utf8_json_parse_errors(start_server, raw):
    status, _, body = request(start_server().endpoint_url, body=raw)
    assert status in (200, 400)
    reply = json.loads(body)
    assert set(reply) == {"id", "jsonrpc", "error"}
    assert reply["id"] is None and reply["jsonrpc"] == "2.0" and reply["error"]["code"] == -32700


def test_rpc_errors_and_missing_arguments(start_server):
    dispatcher = Mock(side_effect=echo)
    url = start_server(dispatcher).endpoint_url
    invalid = [
        ([], -32600), ("not an object", -32600), ({}, -32600),
        ({"jsonrpc": "1.0", "method": "ping", "id": 1}, -32600),
        ({"jsonrpc": "2.0", "id": 1}, -32600),
        ({"jsonrpc": "2.0", "method": "ping", "id": True}, -32600),
        ({"jsonrpc": "2.0", "method": "unknown", "id": 3}, -32601),
    ]
    for params in ({}, {"name": 1}, [], None, {"name": "lyria_list_cues", "arguments": []},
                   {"name": "lyria_list_cues", "arguments": None}):
        invalid.append(({"jsonrpc": "2.0", "method": "tools/call", "id": 2, "params": params}, -32602))
    for message, code in invalid:
        _, reply = post(url, message)
        assert set(reply) == {"jsonrpc", "id", "error"}
        assert reply["jsonrpc"] == "2.0" and reply["error"]["code"] == code and reply["error"]["message"]
    dispatcher.assert_not_called()
    assert_success(rpc(url, "tools/call", {"name": "lyria_get_project_summary"}), echo("lyria_get_project_summary", {}))


IDS = [f"m{i}" for i in range(201)]
EDITS = [{"cue_id": cue_id, "text": ""} for cue_id in IDS]
INVALID_ARGUMENTS = {
    "lyria_get_project_summary": [{"unknown": 1}],
    "lyria_list_cues": [{"offset": -1}, {"limit": True}, {"limit": 0}, {"limit": 201},
                         {"filter": "draft"}, {"speaker_id": None}, {"collapse_fx_layers": "true"}, {"collapse_fx_layers": 0}],
    "lyria_get_cue": [{}, {"cue_id": ""}],
    "lyria_search_cues": [{}, {"regex": True}, {"query": "q", "regex": 1}, {"time_from": -1}, {"time_to": 1, "limit": 101}],
    "lyria_check_issues": [{"max_chars_per_line": 9}, {"max_chars_per_line": 201}, {"min_duration": 0.049}, {"max_duration": 0.99}],
    "lyria_get_history_summary": [{"limit": 101}, {"limit": 1.5}],
    "lyria_preview_export": [{}, {"format": "txt"}, {"format": "srt", "max_lines": 501}, {"format": "ass", "bilingual": 0}],
    "lyria_update_cue_text": [{"cue_id": "m1", "clear_override": True}, {"cue_id": "m1", "text": None}],
    "lyria_update_cue_time": [{"cue_id": "m1", **values} for values in (
        {}, {"clear_timing": False}, {"start": 5.0, "end": 3.0}, {"start": 1, "end": 1},
        {"start": -1}, {"start": True}, {"start": "NaN"}, {"end": -1})],
    "lyria_batch_update_cues": [{"edits": edits} for edits in (
        [], EDITS, ["m1"], [{"text": "hi"}], [{"cue_id": "m1"}], [{"cue_id": "m1", "locked": True}],
        [{"cue_id": "m1", "confirmed": 1}], [EDITS[0], {"cue_id": "m2", "start": 2, "end": 1}])],
    "lyria_confirm_cues": [{"cue_ids": []}, {"cue_ids": IDS}, {"cue_ids": [""]}, {"cue_ids": [False]}],
    "lyria_set_cue_lock": [{"cue_ids": ["m1"]}, {"cue_ids": ["m1"], "locked": 1}],
    "lyria_assign_speaker_or_style": [{"cue_ids": ["m1"]}, {"cue_ids": ["m1"], "style_name": 0}],
    "lyria_add_cue": [{"start": 0}, {"end": 1}, {"start": 1, "end": 1}, {"start": -1, "end": 0}],
    "lyria_split_or_merge_cues": [
        {"action": "merge", "cue_ids": IDS[:1]}, {"action": "merge", "cue_ids": IDS[:51]},
        {"action": "delete", "cue_ids": IDS[:101]}, {"action": "split", "cue_ids": IDS[:2]},
        {"action": "split", "cue_ids": IDS[:1], "split_char_index": 0},
        {"action": "merge", "cue_ids": IDS[:2], "split_time": 0},
        {"action": "delete", "cue_ids": IDS[:1], "split_char_index": 1},
    ],
    "lyria_seek_and_select": [{}, {"frame": 0, "time_seconds": 0}, {"frame": False}, {"time_seconds": -1}],
    "lyria_undo_or_redo": [{"action": "replay"}, {"action": "undo", "steps": 0}, {"action": "redo", "steps": 21}],
}

INVALID_ARGUMENTS.update({
    "lyria_set_cue_ass_effects": [
        {"cue_ids": ["m1"]}, {"cue_ids": ["m1"], "offset_x": 4000.01},
        {"cue_ids": ["m1"], "offset_y": False},
    ],
    "lyria_list_fx_presets": [{"category": "preset"}, {"extra": True}],
    "lyria_duplicate_cues_as_layer": [
        {}, {"cue_ids": []}, {"cue_ids": ["m1"], "target_layer": 1000},
        {"cue_ids": ["m1"], "offset_y": -4000.01}, {"cue_ids": ["m1"], "select_new": 1},
    ],
    "lyria_apply_ass_fx": [
        {}, {"category": "svg"}, {"category": "glow", "scope": "track"},
        {"category": "glow", "glow_alpha": 256}, {"category": "glow", "blur": 100.1},
        {"category": "fad", "fade_out_ms": 60001}, {"category": "trans", "fax": -20.1},
        {"category": "clip", "clip_inverse": 1}, {"category": "grad", "grad_mode": "bad"},
    ],
    "lyria_insert_svg_vector_cue": [
        {}, {"svg_preset": ""}, {"svg_preset": "star", "start": -0.1},
        {"svg_preset": "star", "start": 2, "end": 2},
        {"svg_text": "M0 0L1 1", "start": 2, "end": 1},
        {"svg_preset": "star", "max_width": 3841},
    ],
})

INVALID_ARGUMENTS.update({
    "lyria_list_layer_groups": [{"include_singletons": 1}, {"unexpected": True}],
    "lyria_probe_video_encoders": [{"codec_family": "h265"}, {"force_refresh": "true"}],
    "lyria_export_hardsub_video": [
        {}, {"output_path": ""}, {"output_path": "export.mp4", "container": "avi"},
        {"output_path": "export.mp4", "encoder": "copy"},
        {"output_path": "export.mp4", "codec_family": "vp9"},
        {"output_path": "export.mp4", "quality": "low"},
        {"output_path": "export.mp4", "audio_mode": "mp3"},
        {"output_path": "export.mp4", "draft": 1},
        {"output_path": "export.mp4", "skip_missing_times": "false"},
        {"output_path": "export.mp4", "video_path": None},
    ],
})


@pytest.mark.parametrize("name", INVALID_ARGUMENTS)
def test_invalid_arguments_never_reach_dispatcher(start_server, name):
    dispatcher = Mock(side_effect=echo)
    url = start_server(dispatcher, read_only=False).endpoint_url
    for arguments in INVALID_ARGUMENTS[name]:
        assert_tool_error(call(url, name, arguments), "INVALID_ARGUMENTS")
    dispatcher.assert_not_called()


def test_nonfinite_numbers_at_python_and_json_boundaries(start_server):
    dispatcher = Mock(side_effect=echo)
    url = start_server(dispatcher, read_only=False).endpoint_url
    for value in (float("nan"), float("inf"), -float("inf")):
        with pytest.raises(McpToolError) as caught:
            validate_tool_arguments("lyria_update_cue_time", {"cue_id": "m1", "start": value})
        assert caught.value.code == "INVALID_ARGUMENTS"
    # 1e999 is valid JSON and decodes as float infinity. Bare NaN is a JSON syntax error.
    raw = (b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"lyria_update_cue_time",'
           b'"arguments":{"cue_id":"m1","start":1e999}}}')
    status, _, body = request(url, body=raw)
    assert status == 200
    assert_tool_error(json.loads(body)["result"], "INVALID_ARGUMENTS")
    dispatcher.assert_not_called()


def test_valid_field_combinations_and_inclusive_boundaries(start_server):
    url = start_server(read_only=False).endpoint_url
    examples = [
        ("lyria_list_cues", {"offset": 0, "limit": 200, "filter": "overlap", "speaker_id": ""}),
        ("lyria_search_cues", {"query": "歌", "regex": True, "time_to": 0, "limit": 100}),
        ("lyria_check_issues", {"min_duration": 0.05, "max_duration": 1.0, "max_chars_per_line": 10}),
        ("lyria_preview_export", {"format": "lrc", "bilingual": False, "include_draft": True, "max_lines": 500}),
        ("lyria_update_cue_time", {"cue_id": "m1", "clear_timing": True}),
        ("lyria_update_cue_time", {"cue_id": "m1", "start": 0}),
        ("lyria_batch_update_cues", {"edits": EDITS[:200], "history_label": "批量"}),
        ("lyria_confirm_cues", {"cue_ids": IDS[:200], "confirmed": False}),
        ("lyria_assign_speaker_or_style", {"cue_ids": ["m1"], "style_name": "Default"}),
        ("lyria_add_cue", {"after_cue_id": "m1", "start": 0, "end": 0.5, "text": "新句"}),
        ("lyria_split_or_merge_cues", {"action": "split", "cue_ids": ["m1"], "split_time": 0, "split_char_index": 1}),
        ("lyria_split_or_merge_cues", {"action": "merge", "cue_ids": IDS[:50]}),
        ("lyria_split_or_merge_cues", {"action": "delete", "cue_ids": IDS[:100]}),
        ("lyria_seek_and_select", {"cue_id": "m1", "time_seconds": 0}),
        ("lyria_undo_or_redo", {"action": "redo", "steps": 20}),
        ("lyria_set_cue_ass_effects", {"cue_ids": ["m1"], "offset_x": -4000, "offset_y": 4000}),
        ("lyria_list_fx_presets", {"category": "svg"}),
        ("lyria_duplicate_cues_as_layer", {"cue_ids": ["m1"], "target_layer": 999, "offset_x": 0.5}),
        ("lyria_apply_ass_fx", {"category": "clip", "clip_x1": -4000, "clip_y2": 8000, "clip_inverse": True}),
        ("lyria_insert_svg_vector_cue", {"svg_text": "M0 0 L1 1", "cue_id": "m1"}),
        ("lyria_insert_svg_vector_cue", {"svg_preset": "heart", "start": 0, "end": 1}),
        ("lyria_list_cues", {"collapse_fx_layers": True}),
        ("lyria_list_layer_groups", {"include_singletons": True}),
        ("lyria_probe_video_encoders", {"codec_family": "hevc", "force_refresh": True}),
        ("lyria_export_hardsub_video", {"output_path": "export.mkv", "video_path": "in.mp4",
                                        "container": "mkv", "encoder": "hevc_qsv", "codec_family": "hevc",
                                        "quality": "compact", "audio_mode": "copy", "draft": True,
                                        "skip_missing_times": True}),
    ]
    for name, arguments in examples:
        expected = {**ALL_TOOLS[name].defaults, **arguments}
        assert_success(call(url, name, arguments), echo(name, expected))


def test_direct_protocol_api_and_schema_copy():
    assert validate_tool_arguments("lyria_get_project_summary", None) == {}
    assert get_tool_spec("missing") is None
    with pytest.raises(McpToolError) as caught:
        validate_tool_arguments("missing", {})
    assert caught.value.code == "UNKNOWN_TOOL"
    spec = get_tool_spec("lyria_get_cue")
    spec.to_mcp_tool()["inputSchema"]["properties"].clear()
    assert validate_tool_arguments(spec.name, {"cue_id": "m1"}) == {"cue_id": "m1"}


def test_dispatcher_error_envelopes_and_recovery(start_server):
    errors = [
        McpToolError("LOCKED_CUE", "句子已锁定"),
        McpToolError("CUE_NOT_FOUND", "未找到句子", {"cue_id": "m1"}),
        McpToolError("NO_ACTIVE_PROJECT", "未打开工程"),
        RuntimeError("boom"), TimeoutError("bridge failed"),
    ]
    dispatcher = Mock(side_effect=[*errors, [], {"bad": float("nan")}, {"ok": True}])
    url = start_server(dispatcher, read_only=False).endpoint_url
    for exc in errors:
        result = call(url, "lyria_update_cue_text", {"cue_id": "m1", "text": "新文本"})
        if isinstance(exc, McpToolError):
            assert assert_tool_error(result, exc.code) == {"code": exc.code, "message": exc.message, "details": exc.details}
        else:
            assert assert_tool_error(result, "TOOL_EXECUTION_ERROR")["message"] == str(exc)
    for _ in range(2):
        assert_tool_error(call(url, "lyria_get_project_summary", {}), "TOOL_EXECUTION_ERROR")
    assert_success(call(url, "lyria_get_project_summary", {}), {"ok": True})


def test_protocol_internal_error_envelope(start_server, monkeypatch):
    spec = get_tool_spec("lyria_get_cue")
    with monkeypatch.context() as patch:
        patch.setattr(type(spec), "to_mcp_tool", Mock(side_effect=RuntimeError("internal")))
        url = start_server().endpoint_url
        message = {"jsonrpc": "2.0", "id": "list", "method": "tools/list"}
        status, reply = post(url, message)
        assert status == 200 and set(reply) == {"jsonrpc", "id", "error"}
        assert reply["id"] == "list" and reply["error"]["code"] == -32603
    assert len(rpc(url, "tools/list")["tools"]) == 33


def test_dispatch_timeout_returns_while_callback_is_still_running(start_server):
    release, finished = threading.Event(), threading.Event()

    def dispatcher(name, arguments):
        if name == "lyria_get_project_summary":
            time.sleep(0.35)
            release.wait(4)
            finished.set()
        return echo(name, arguments)

    server = start_server(dispatcher, dispatch_timeout_seconds=0.15)
    try:
        start = time.monotonic()
        result = call(server.endpoint_url, "lyria_get_project_summary", {})
        elapsed = time.monotonic() - start
        assert_tool_error(result, "DISPATCH_TIMEOUT")
        assert 0.10 <= elapsed < 1.5 and not finished.is_set()
        assert rpc(server.endpoint_url, "ping") == {}
        args = {"cue_id": "m2"}
        assert_success(call(server.endpoint_url, "lyria_get_cue", args), echo("lyria_get_cue", args))
        server.stop()
        assert not server.is_running and not finished.is_set()
    finally:
        release.set()
    assert finished.wait(2)


def test_timed_out_queued_write_is_cancelled(start_server):
    release = threading.Event()
    four_running = threading.Event()
    lock = threading.Lock()
    seen = []

    def dispatcher(name, arguments):
        with lock:
            seen.append(name)
            if len(seen) == 4:
                four_running.set()
        if name == "lyria_get_cue":
            release.wait(4)
        return echo(name, arguments)

    url = start_server(dispatcher, read_only=False, dispatch_timeout_seconds=0.15).endpoint_url
    with ThreadPoolExecutor(max_workers=4) as clients:
        futures = [clients.submit(call, url, "lyria_get_cue", {"cue_id": f"m{i}"}) for i in range(4)]
        try:
            assert four_running.wait(2)
            assert_tool_error(call(url, "lyria_add_cue", {}), "DISPATCH_TIMEOUT")
            for future in futures:
                assert_tool_error(future.result(1), "DISPATCH_TIMEOUT")
        finally:
            release.set()
    assert_success(call(url, "lyria_get_project_summary", {}), echo("lyria_get_project_summary", {}))
    with lock:
        assert seen == ["lyria_get_cue"] * 4 + ["lyria_get_project_summary"]


def test_switching_to_read_only_blocks_an_already_queued_write(start_server, monkeypatch):
    workers_busy = threading.Barrier(5, timeout=3)
    release = threading.Event()
    validated_write = threading.Event()
    dispatched_write = threading.Event()

    def observe_validation(name, args):
        checked = validate_tool_arguments(name, args)
        if name == "lyria_add_cue":
            validated_write.set()
        return checked

    def dispatcher(name, args):
        if name == "lyria_get_cue":
            workers_busy.wait()
            release.wait(4)
        else:
            dispatched_write.set()
        return echo(name, args)

    monkeypatch.setattr("lyricsync.mcp_server.validate_tool_arguments", observe_validation)
    server = start_server(dispatcher, read_only=False)
    url = server.endpoint_url
    with ThreadPoolExecutor(max_workers=5) as clients:
        reads = [clients.submit(call, url, "lyria_get_cue", {"cue_id": f"m{i}"}) for i in range(4)]
        try:
            workers_busy.wait()
            write = clients.submit(call, url, "lyria_add_cue", {})
            assert validated_write.wait(2)
            server.update_runtime_policy(read_only=True)
        finally:
            release.set()
        assert_tool_error(write.result(2), "READ_ONLY_MODE")
        assert all(future.result(2)["isError"] is False for future in reads)
    assert not dispatched_write.is_set()


def test_sixteen_concurrent_mixed_clients(start_server):
    clients_ready = threading.Barrier(16, timeout=5)
    four_running = threading.Event()
    lock = threading.Lock()
    active = peak = 0

    def dispatcher(name, arguments):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
            if active == 4:
                four_running.set()
        try:
            assert four_running.wait(3)
            return echo(name, arguments)
        finally:
            with lock:
                active -= 1

    url = start_server(dispatcher, read_only=False).endpoint_url

    def client(index):
        if index % 2:
            name, args = "lyria_get_cue", {"cue_id": f"m{index}"}
        else:
            name, args = "lyria_update_cue_text", {"cue_id": f"m{index}", "text": f"歌词 {index}"}
        clients_ready.wait()
        result = call(url, name, args, request_id=index)
        assert_success(result, echo(name, {**ALL_TOOLS[name].defaults, **args}))

    with ThreadPoolExecutor(max_workers=16) as clients:
        list(clients.map(client, range(16)))
    assert peak == 4 and active == 0


@pytest.mark.parametrize("client,url_key", [
    ("generic", "endpoint"), ("claude_desktop", "url"), ("cursor", "url"), ("antigravity", "serverUrl"),
])
def test_generated_client_config_connects(start_server, client, url_key):
    server = start_server()
    for token in ("", "client-secret"):
        server.update_runtime_policy(auth_token=token)
        snippet = server.client_config_snippet(client)
        expected = {url_key: server.endpoint_url}
        if token:
            expected["headers"] = {"Authorization": f"Bearer {token}"}
        if client == "generic":
            assert snippet == {**expected, "transport": "streamable-http"}
            assert server.client_config_snippet() == snippet
            entry = snippet
        else:
            assert snippet == {"mcpServers": {"lyria-studio": expected}}
            entry = snippet["mcpServers"]["lyria-studio"]
        assert rpc(entry[url_key], "ping", headers=entry.get("headers")) == {}
