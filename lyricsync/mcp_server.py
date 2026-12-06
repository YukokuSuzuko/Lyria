"""Loopback-only MCP Streamable HTTP transport for Lyria STUDIO."""

from __future__ import annotations

import json
import math
import re
import secrets
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

from . import __version__
from .mcp_protocol import TOOL_SPECS, McpToolError, get_tool_spec, validate_tool_arguments


_VERSION = __version__.lstrip("v")
_PROTOCOL = "2025-03-26"
_HOST_HEADER = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::([0-9]+))?", re.ASCII | re.I)
_ORIGIN_HEADER = re.compile(r"http://(?:127\.0\.0\.1|localhost|\[::1\]):([0-9]+)", re.ASCII | re.I)


@dataclass(frozen=True)
class McpServerConfig:
    """Configuration for the local MCP HTTP listener."""

    host: str = "127.0.0.1"
    port: int = 11451
    read_only: bool = True
    auth_token: str = ""
    allow_python_exec: bool = False
    dispatch_timeout_seconds: float = 15.0
    max_body_bytes: int = 2 * 1024 * 1024

    def __post_init__(self) -> None:
        if self.host not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("host must be 127.0.0.1, localhost, or ::1")
        if type(self.port) is not int or not 0 <= self.port <= 65535:
            raise ValueError("port must be an integer in 0..65535")
        if type(self.max_body_bytes) is not int or self.max_body_bytes < 0:
            raise ValueError("max_body_bytes must be a non-negative integer")
        if not math.isfinite(self.dispatch_timeout_seconds) or self.dispatch_timeout_seconds < 0:
            raise ValueError("dispatch_timeout_seconds must be finite and non-negative")
        if (not isinstance(self.read_only, bool) or not isinstance(self.auth_token, str)
                or not isinstance(self.allow_python_exec, bool)):
            raise ValueError("read_only/allow_python_exec must be booleans and auth_token must be a string")


ToolDispatcher = Callable[[str, dict[str, Any]], dict[str, Any]]


def _rpc_error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _tool_error(error: McpToolError) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": f"{error.code}: {error.message}"}],
        "structuredContent": {"code": error.code, "message": error.message, "details": error.details},
        "isError": True,
    }


def _reject_json_constant(token):
    raise ValueError(f"Invalid JSON constant {token}")


def _valid_id(value):
    if isinstance(value, float):
        return math.isfinite(value)
    return value is None or type(value) in (str, int)


class _LoopbackHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    allow_reuse_port = False
    request_queue_size = 64

    def __init__(self, config: McpServerConfig, dispatcher: ToolDispatcher, policy_snapshot):
        self.config = config
        self.dispatcher = dispatcher
        self.policy_snapshot = policy_snapshot
        self._clients: set[socket.socket] = set()
        self._clients_lock = threading.Lock()
        self.address_family = socket.AF_INET6 if config.host == "::1" else socket.AF_INET
        bind_host = "127.0.0.1" if config.host == "localhost" else config.host
        super().__init__((bind_host, config.port), _RequestHandler)
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="LyriaMcpDispatch")

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def get_request(self):
        client, address = super().get_request()
        with self._clients_lock:
            self._clients.add(client)
        return client, address

    def close_request(self, request):
        with self._clients_lock:
            self._clients.discard(request)
        super().close_request(request)

    def close(self):
        self.server_close()
        self.executor.shutdown(wait=False, cancel_futures=True)
        # Wake handlers parked on idle keep-alive connections or partial bodies.
        with self._clients_lock:
            for client in self._clients:
                try:
                    client.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    @staticmethod
    def _check_policy(spec, policy):
        read_only, token, allow_python_exec = policy
        if read_only and not spec.read_only:
            raise McpToolError("READ_ONLY_MODE", "当前为只读模式，禁止写操作")
        if spec.name == "lyria_execute_python":
            if not allow_python_exec:
                raise McpToolError("PYTHON_EXEC_DISABLED", "未开启「允许高级脚本执行」，已拒绝执行 Python。")
            if not token:
                raise McpToolError("AUTH_TOKEN_REQUIRED", "使用高级脚本接口前必须先配置非空访问令牌。")

    def _dispatch(self, spec, arguments):
        try:
            # A write may have waited for one of the four workers during a policy change.
            self._check_policy(spec, self.policy_snapshot())
            result = self.dispatcher(spec.name, arguments)
            if not isinstance(result, dict):
                raise TypeError("dispatcher must return a JSON object")
            text = json.dumps(result, ensure_ascii=False, allow_nan=False)
            return {"content": [{"type": "text", "text": text}], "structuredContent": result, "isError": False}
        except McpToolError:
            raise
        except Exception as exc:
            # Also distinguishes a callback's own TimeoutError from a future wait timeout.
            raise McpToolError("TOOL_EXECUTION_ERROR", str(exc) or type(exc).__name__) from exc

    def _call_tool(self, name, arguments, policy):
        try:
            spec = get_tool_spec(name)
            if spec is None:
                raise McpToolError("UNKNOWN_TOOL", f"未知工具 {name!r}")
            self._check_policy(spec, policy)
            validated = validate_tool_arguments(name, arguments)
            future = self.executor.submit(self._dispatch, spec, validated)
            timeout = self.config.dispatch_timeout_seconds
            if spec.name == "lyria_export_hardsub_video" and timeout == 15.0:
                timeout = 600.0
            try:
                return future.result(timeout=timeout)
            except TimeoutError:
                future.cancel()
                raise McpToolError("DISPATCH_TIMEOUT", "等待工具调度超时") from None
        except McpToolError as exc:
            return _tool_error(exc)
        except Exception as exc:
            return _tool_error(McpToolError("TOOL_EXECUTION_ERROR", str(exc) or type(exc).__name__))

    def rpc_reply(self, message, policy):
        request_id = message.get("id") if isinstance(message, dict) else None
        if not _valid_id(request_id):
            return _rpc_error(None, -32600, "Invalid request id")
        if (not isinstance(message, dict) or message.get("jsonrpc") != "2.0"
                or not isinstance(message.get("method"), str)):
            return _rpc_error(request_id, -32600, "Invalid JSON-RPC 2.0 request")

        method = message["method"]
        params = message.get("params", {})
        if not isinstance(params, (dict, list)):
            return _rpc_error(request_id, -32602, "params must be an object or array")
        notification = "id" not in message
        if method == "initialize":
            result = {
                "protocolVersion": _PROTOCOL, "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "lyria-studio", "version": _VERSION},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": [spec.to_mcp_tool() for spec in TOOL_SPECS]}
        elif method == "tools/call":
            if (not isinstance(params, dict) or not isinstance(params.get("name"), str)
                    or not isinstance(params.get("arguments", {}), dict)):
                if notification:
                    return None
                return _rpc_error(request_id, -32602, "tools/call requires a string name and object arguments")
            result = self._call_tool(params["name"], params.get("arguments", {}), policy)
        elif notification:
            # Includes notifications/initialized and future client notifications.
            return None
        else:
            return _rpc_error(request_id, -32601, "Method not found")
        if notification:
            return None
        return {"jsonrpc": "2.0", "id": request_id, "result": result}


class _RequestHandler(BaseHTTPRequestHandler):
    server: _LoopbackHTTPServer
    protocol_version = "HTTP/1.1"
    timeout = 15.0

    def log_message(self, format, *args):
        # An embedded Windows GUI may have no stderr.
        pass

    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _reply(self, status, payload=None, headers=None):
        body = b"" if payload is None else json.dumps(payload, allow_nan=False).encode("utf-8")
        self.send_response(status)
        if payload is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if self.close_connection:
            self.send_header("Connection", "close")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def _reject(self, status, reason, headers=None):
        self.close_connection = True
        self._reply(status, {"error": reason}, headers)
        return False

    def _authorized(self, token):
        if not token:
            return True
        values = self.headers.get_all("Authorization", [])
        if len(values) == 1:
            scheme, _, credential = values[0].partition(" ")
            if scheme.lower() == "bearer" and secrets.compare_digest(credential.encode(), token.encode()):
                return True
        return self._reject(401, "Bearer authentication required", {"WWW-Authenticate": "Bearer"})

    def handle_expect_100(self):
        # Send 100 only after access and body length checks in do_POST.
        return True

    def parse_request(self):
        if not super().parse_request():
            return False
        hosts = self.headers.get_all("Host", [])
        match = _HOST_HEADER.fullmatch(hosts[0].strip(" \t")) if len(hosts) == 1 else None
        if not match or (match[1] is not None and match[1].lstrip("0") != str(self.server.server_port)):
            return self._reject(403, "Forbidden Host")

        origins = self.headers.get_all("Origin", [])
        if origins:
            om = _ORIGIN_HEADER.fullmatch(origins[0].strip(" \t")) if len(origins) == 1 else None
            if not om or om[1].lstrip("0") != str(self.server.server_port):
                return self._reject(403, "Forbidden Origin")
        sec_site = self.headers.get("Sec-Fetch-Site", "").strip().lower()
        if sec_site and sec_site not in ("same-origin", "none"):
            return self._reject(403, "Forbidden cross-site request")

        if self.path == "/mcp":
            _, token, _ = self.server.policy_snapshot()
            if not self._authorized(token):
                return False
            allowed = "POST"
        elif self.path == "/health":
            allowed = "GET"
        else:
            return self._reject(404, "Endpoint not found")
        if self.command != allowed:
            return self._reject(405, "Method not allowed", {"Allow": allowed})
        return True

    def do_GET(self):
        read_only, token, _ = self.server.policy_snapshot()
        self._reply(200, {
            "ok": True, "server": "lyria-studio-mcp", "version": _VERSION, "protocolVersion": _PROTOCOL,
            "read_only": read_only, "auth_required": bool(token),
        })

    def _content_length(self):
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or "Transfer-Encoding" in self.headers:
            return None
        raw = lengths[0].strip(" \t")
        if not raw.isascii() or not raw.isdecimal():
            return None
        try:
            length = int(raw)
        except ValueError:
            return None
        return length if length <= self.server.config.max_body_bytes else None

    def do_POST(self):
        ctypes = self.headers.get_all("Content-Type", [])
        if ctypes:
            if len(ctypes) != 1 or ctypes[0].split(";", 1)[0].strip().lower() != "application/json":
                self._reject(415, "Unsupported Media Type")
                return
        length = self._content_length()
        if length is None:
            self._reject(413, "A single bounded Content-Length is required")
            return
        if self.headers.get("Expect", "").lower() == "100-continue":
            self.send_response_only(100)
            self.end_headers()

        body = bytearray()
        while len(body) < length:
            chunk = self.rfile.read(min(length - len(body), 64 * 1024))
            if not chunk:
                self.close_connection = True
                self._reply(400, _rpc_error(None, -32700, "Incomplete JSON body"))
                return
            body.extend(chunk)
        try:
            message = json.loads(body.decode("utf-8"), parse_constant=_reject_json_constant)
        except (ValueError, RecursionError):
            self._reply(400, _rpc_error(None, -32700, "Invalid UTF-8 JSON"))
            return

        # A client may have been uploading while the UI changed token and permissions.
        policy = self.server.policy_snapshot()
        _, token, _ = policy
        if not self._authorized(token):
            return
        try:
            reply = self.server.rpc_reply(message, policy)
            self._reply(202 if reply is None else 200, reply)
        except (ConnectionError, TimeoutError):
            raise
        except Exception:
            request_id = message.get("id") if isinstance(message, dict) else None
            self._reply(200, _rpc_error(request_id if _valid_id(request_id) else None,
                                        -32603, "Internal JSON-RPC error"))


class LyriaMcpServer:
    """Threaded, local MCP listener with a caller-supplied dispatcher."""

    def __init__(self, config: McpServerConfig, dispatcher: ToolDispatcher) -> None:
        self._config = config
        self._dispatcher = dispatcher
        self._lifecycle_lock = threading.Lock()
        self._policy_lock = threading.Lock()
        self._read_only = config.read_only
        self._token = config.auth_token
        self._allow_python_exec = config.allow_python_exec
        self._httpd: _LoopbackHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> tuple[str, int]:
        with self._lifecycle_lock:
            if self._httpd is None:
                httpd = _LoopbackHTTPServer(self._config, self._dispatcher, self._policy_snapshot)
                thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05},
                                          name="LyriaMcpHTTP", daemon=True)
                try:
                    thread.start()
                except BaseException:
                    httpd.close()
                    raise
                self._httpd, self._thread = httpd, thread
            return self._config.host, self._httpd.server_port

    def stop(self, timeout: float = 3.0) -> None:
        with self._lifecycle_lock:
            if self._httpd is None:
                return
            self._httpd.shutdown()
            self._httpd.close()
            self._thread.join(timeout)
            self._httpd, self._thread = None, None

    @property
    def is_running(self) -> bool:
        with self._lifecycle_lock:
            return self._thread is not None and self._thread.is_alive()

    @property
    def bound_port(self) -> int:
        with self._lifecycle_lock:
            return self._config.port if self._httpd is None else self._httpd.server_port

    @property
    def endpoint_url(self) -> str:
        host = "[::1]" if self._config.host == "::1" else self._config.host
        return f"http://{host}:{self.bound_port}/mcp"

    def _policy_snapshot(self) -> tuple[bool, str, bool]:
        with self._policy_lock:
            return self._read_only, self._token, self._allow_python_exec

    def update_runtime_policy(
        self,
        *,
        read_only: bool | None = None,
        auth_token: str | None = None,
        allow_python_exec: bool | None = None,
    ) -> None:
        if read_only is not None and not isinstance(read_only, bool):
            raise ValueError("read_only must be a boolean")
        if auth_token is not None and not isinstance(auth_token, str):
            raise ValueError("auth_token must be a string")
        if allow_python_exec is not None and not isinstance(allow_python_exec, bool):
            raise ValueError("allow_python_exec must be a boolean")
        with self._policy_lock:
            if read_only is not None:
                self._read_only = read_only
            if auth_token is not None:
                self._token = auth_token
            if allow_python_exec is not None:
                self._allow_python_exec = allow_python_exec

    def client_config_snippet(self, client: str = "generic") -> dict[str, Any]:
        endpoint = self.endpoint_url
        _, token, _ = self._policy_snapshot()
        headers = {"headers": {"Authorization": f"Bearer {token}"}} if token else {}
        if client == "generic":
            return {"endpoint": endpoint, "transport": "streamable-http", **headers}
        if client == "codex":
            http_headers = {"http_headers": {"Authorization": f"Bearer {token}"}} if token else {}
            return {"mcp_servers": {"lyria": {"url": endpoint, **http_headers}}}
        if client not in ("claude_desktop", "cursor", "antigravity"):
            raise ValueError(f"Unknown MCP client: {client!r}")
        url_key = "serverUrl" if client == "antigravity" else "url"
        return {"mcpServers": {"lyria": {url_key: endpoint, **headers}}}
