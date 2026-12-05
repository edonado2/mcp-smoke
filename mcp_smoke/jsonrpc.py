"""Minimal, dependency-free JSON-RPC client for MCP over stdio.

One reader thread, id-matched responses, hard timeouts, and a bounded stderr
tail so a failing server can be diagnosed without leaking its whole log.
"""
from __future__ import annotations

import json
import queue
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any


class MCPError(Exception):
    """A protocol-level failure (bad JSON, JSON-RPC error, closed pipe)."""

    def __init__(self, message: str, code: int | None = None, data: Any = None):
        super().__init__(message)
        self.code = code
        self.data = data


class MCPTimeout(MCPError):
    pass


@dataclass
class Handshake:
    era: str            # "modern" | "legacy"
    protocol: str       # negotiated protocol version
    server_name: str
    server_version: str
    capabilities: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)


class StdioClient:
    """Spawns an MCP server and speaks newline-delimited JSON-RPC to it."""

    def __init__(self, command: list[str], timeout: float = 10.0,
                 probe_timeout: float = 1.5, stderr_tail: int = 40) -> None:
        self.command = command
        self.timeout = timeout
        self.probe_timeout = probe_timeout
        self._seq = 0
        self._lock = threading.Lock()
        self._pending: dict[int, queue.Queue] = {}
        self._notifications: list[dict] = []
        self._stderr: list[str] = []
        self._stderr_tail = stderr_tail
        self._closed = threading.Event()
        self._fatal: str | None = None
        self._negotiated: str | None = None

        try:
            self.proc = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                encoding="utf-8",
                errors="replace",
            )
        except FileNotFoundError as exc:
            raise MCPError(f"command not found: {command[0]}") from exc
        except OSError as exc:
            raise MCPError(f"could not start server: {exc}") from exc

        self._reader = threading.Thread(target=self._read_stdout, daemon=True)
        self._reader.start()
        self._errreader = threading.Thread(target=self._read_stderr, daemon=True)
        self._errreader.start()

    # -- lifecycle -------------------------------------------------------
    def close(self) -> None:
        self._closed.set()
        proc = self.proc
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except (subprocess.TimeoutExpired, OSError):
                try:
                    proc.kill()
                except OSError:
                    pass
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream:
                    stream.close()
            except OSError:
                pass

    def __enter__(self) -> StdioClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- io --------------------------------------------------------------
    def _read_stdout(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                # A server that writes non-JSON to stdout breaks every client;
                # keep the first offence so the report can quote it.
                if self._fatal is None:
                    self._fatal = line[:200]
                continue
            if not isinstance(msg, dict):
                continue
            if "id" in msg and msg["id"] is not None and ("result" in msg or "error" in msg):
                q = self._pending.get(int(msg["id"]))
                if q is not None:
                    q.put(msg)
            elif "method" in msg and "id" in msg:
                # Server-initiated request (sampling/elicitation). Not needed
                # for a smoke test; answer with method-not-found.
                self._send({
                    "jsonrpc": "2.0",
                    "id": msg["id"],
                    "error": {"code": -32601, "message": "client does not support this request"},
                })
            else:
                self._notifications.append(msg)
        self._closed.set()
        for q in list(self._pending.values()):
            q.put(None)

    def _read_stderr(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            self._stderr.append(line.rstrip())
            if len(self._stderr) > self._stderr_tail:
                del self._stderr[0]

    def _send(self, payload: dict) -> None:
        if self.proc.stdin is None or self.proc.stdin.closed:
            raise MCPError("server stdin is closed")
        try:
            self.proc.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, ValueError) as exc:
            raise MCPError(f"server stopped reading input: {exc}") from exc

    def notify(self, method: str, params: dict | None = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def request(self, method: str, params: dict | None = None,
                timeout: float | None = None) -> dict:
        params = dict(params or {})
        if self._negotiated and "_meta" not in params:
            # Modern servers may read protocol context from every request.
            params["_meta"] = {
                "io.modelcontextprotocol/protocolVersion": self._negotiated,
                "io.modelcontextprotocol/clientInfo": {"name": "mcp-smoke", "version": "0.1.0"},
            }
        with self._lock:
            self._seq += 1
            rid = self._seq
        box: queue.Queue = queue.Queue(maxsize=1)
        self._pending[rid] = box
        try:
            self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
            try:
                msg = box.get(timeout=timeout or self.timeout)
            except queue.Empty:
                raise MCPTimeout(
                    f"{method}: no response in {timeout or self.timeout:g}s"
                ) from None
        finally:
            self._pending.pop(rid, None)

        if msg is None:
            detail = f" ({self._stderr[-1]})" if self._stderr else ""
            raise MCPError(f"{method}: server exited before responding{detail}")
        if "error" in msg:
            err = msg["error"] or {}
            raise MCPError(
                str(err.get("message") or "JSON-RPC error"),
                code=err.get("code"),
                data=err.get("data"),
            )
        result = msg.get("result")
        if not isinstance(result, dict):
            raise MCPError(f"{method}: result is not an object")
        return result

    # -- protocol --------------------------------------------------------
    def handshake(self) -> Handshake:
        """Speak the newest protocol a server will accept.

        Modern servers answer `server/discover`; legacy servers error or stay
        silent, and we fall back to the `initialize` handshake they expect.
        """
        meta = {
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientInfo": {"name": "mcp-smoke", "version": "0.1.0"},
                "io.modelcontextprotocol/clientCapabilities": {},
            }
        }
        try:
            res = self.request("server/discover", meta, timeout=self.probe_timeout)
            versions = res.get("supportedVersions") or []
            protocol = (
                "2026-07-28" if "2026-07-28" in versions
                else (versions[0] if versions else "unknown")
            )
            self._negotiated = protocol
            info = (res.get("_meta") or {}).get("io.modelcontextprotocol/serverInfo") or {}
            return Handshake(
                era="modern",
                protocol=protocol,
                server_name=str(info.get("name") or "unknown"),
                server_version=str(info.get("version") or ""),
                capabilities=res.get("capabilities") or {},
                raw=res,
            )
        except MCPError:
            # Any failure here means "legacy"; this is what the spec asks.
            pass

        params = {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "mcp-smoke", "version": "0.1.0"},
        }
        res = self.request("initialize", params, timeout=self.timeout)
        try:
            self.notify("notifications/initialized")
        except MCPError:
            pass
        info = res.get("serverInfo") or {}
        return Handshake(
            era="legacy",
            protocol=str(res.get("protocolVersion") or "unknown"),
            server_name=str(info.get("name") or "unknown"),
            server_version=str(info.get("version") or ""),
            capabilities=res.get("capabilities") or {},
            raw=res,
        )

    def list_tools(self, max_pages: int = 20) -> list[dict]:
        tools: list[dict] = []
        cursor = None
        for _ in range(max_pages):
            params = {"cursor": cursor} if cursor else {}
            res = self.request("tools/list", params)
            page = res.get("tools") or []
            if not isinstance(page, list):
                raise MCPError("tools/list: tools is not an array")
            tools.extend([t for t in page if isinstance(t, dict)])
            cursor = res.get("nextCursor")
            if not cursor:
                break
        return tools

    def call_tool(self, name: str, arguments: dict) -> tuple[dict, float]:
        started = time.perf_counter()
        res = self.request("tools/call", {"name": name, "arguments": arguments})
        return res, (time.perf_counter() - started) * 1000

    # -- diagnostics -----------------------------------------------------
    def stderr_tail(self, limit: int = 3) -> list[str]:
        return self._stderr[-limit:]

    def stdout_noise(self) -> str | None:
        return self._fatal
