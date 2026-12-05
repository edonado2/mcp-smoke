"""The probe: handshake, list, price, call, judge."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from . import __version__
from .jsonrpc import Handshake, MCPError, MCPTimeout, StdioClient
from .schema import estimate_tokens, static_issues, synthesize_arguments

WRITE_RE = re.compile(
    r"(^|_)(delete|remove|drop|destroy|write|save|create|update|patch|insert|upsert|"
    r"send|post|put|publish|deploy|execute|exec|run|shell|kill|reset|clear|purge|"
    r"revoke|disable|merge|push|commit|upload|move|rename|set|apply|install|"
    r"uninstall|start|stop|restart|shutdown|edit|add|generate|submit)(_|$)",
    re.I,
)
READ_RE = re.compile(
    r"(^|_)(get|list|search|find|read|fetch|query|lookup|describe|show|status|info|"
    r"stats|count|check|health|ping|validate|preview|render|echo|analyze|analyse|"
    r"export|inspect|resolve|list_)(_|$)",
    re.I,
)
CONTENT_TYPES = {"text", "image", "audio", "resource", "resource_link"}


@dataclass
class ToolResult:
    name: str
    kind: str = "unknown"          # read-only | write | unknown
    tokens: int = 0
    called: bool = False
    latency_ms: float | None = None
    skipped: str | None = None
    arguments: dict = field(default_factory=dict)
    issues: list[dict] = field(default_factory=list)
    output: str | None = None

    @property
    def failed(self) -> bool:
        return any(i["level"] == "fail" for i in self.issues)

    @property
    def warned(self) -> bool:
        return any(i["level"] == "warn" for i in self.issues)


@dataclass
class Report:
    command: list[str]
    server_name: str = "unknown"
    server_version: str = ""
    era: str = "unknown"
    protocol: str = "unknown"
    tools: list[ToolResult] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    stdout_noise: str | None = None
    error: str | None = None
    stderr: list[str] = field(default_factory=list)
    call_mode: str = "read-only"

    @property
    def tokens(self) -> int:
        return sum(t.tokens for t in self.tools)

    @property
    def failures(self) -> list[str]:
        out = [c["message"] for c in self.checks if c.get("level") == "fail"]
        for t in self.tools:
            for issue in t.issues:
                if issue["level"] == "fail":
                    out.append(f"{t.name}: {issue['message']}")
        if self.error:
            out.append(self.error)
        return out

    @property
    def ok(self) -> bool:
        return not self.failures

    def to_json(self) -> dict:
        return {
            "tool": "mcp-smoke",
            "version": __version__,
            "command": self.command,
            "server": {
                "name": self.server_name,
                "version": self.server_version,
                "era": self.era,
                "protocol": self.protocol,
            },
            "callMode": self.call_mode,
            "toolCount": len(self.tools),
            "contextTokens": self.tokens,
            "ok": self.ok,
            "checks": self.checks,
            "tools": [
                {
                    "name": t.name,
                    "kind": t.kind,
                    "tokens": t.tokens,
                    "called": t.called,
                    "latencyMs": round(t.latency_ms, 1) if t.latency_ms is not None else None,
                    "skipped": t.skipped,
                    "arguments": t.arguments,
                    "issues": t.issues,
                    "output": t.output,
                }
                for t in self.tools
            ],
            "failures": self.failures,
            "error": self.error,
            "stderr": self.stderr,
        }


def classify(tool: dict) -> str:
    """Decide whether calling this tool is safe, before touching it."""
    ann = tool.get("annotations")
    if isinstance(ann, dict):
        if ann.get("readOnlyHint") is True:
            return "read-only"
        if ann.get("destructiveHint") is True or ann.get("readOnlyHint") is False:
            return "write"
    name = str(tool.get("name") or "")
    if WRITE_RE.search(name):
        return "write"
    if READ_RE.search(name):
        return "read-only"
    return "unknown"


def _issue(level: str, message: str, code: str = "result") -> dict:
    return {"level": level, "code": code, "message": message}


def _check(checks: list[dict], cid: str, status: str, message: str) -> None:
    level = {"fail": "fail", "warn": "warn"}.get(status, "pass")
    checks.append({"id": cid, "status": status, "level": level, "message": message})


def _validate_result(name: str, result: dict) -> tuple[list[dict], str | None]:
    issues: list[dict] = []
    result_type = result.get("resultType")
    if result_type == "input_required":
        return [], "needs interactive input; not a failure"

    content = result.get("content")
    structured = result.get("structuredContent")
    text = None
    if content is not None:
        if not isinstance(content, list):
            issues.append(_issue("fail", "content is not an array"))
        elif not content:
            issues.append(_issue("fail", "content is empty"))
        else:
            for item in content:
                if not isinstance(item, dict) or item.get("type") not in CONTENT_TYPES:
                    issues.append(_issue("fail", "unrecognised content item"))
                    break
                if item.get("type") == "text":
                    if not isinstance(item.get("text"), str):
                        issues.append(_issue("fail", "text item has no text"))
                        break
                    text = item["text"] if text is None else text + "\n" + item["text"]
    elif not structured:
        issues.append(_issue("fail", "result has neither content nor structuredContent"))

    if result.get("isError"):
        detail = (text or "").strip().replace("\n", " ")[:160]
        issues.append(_issue("fail", "tool reported an error" + (f": {detail}" if detail else "")))

    preview = None
    if text is not None:
        stripped = text.strip()
        if stripped[:1] in ("{", "["):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    preview = f"json · {len(parsed)} keys"
                elif isinstance(parsed, list):
                    preview = f"json · {len(parsed)} items"
                else:
                    preview = "json value"
            except json.JSONDecodeError:
                preview = "text · " + (stripped.splitlines()[0][:64] if stripped else "empty")
        else:
            preview = (stripped.splitlines()[0][:70] if stripped else "empty text")
    elif structured:
        preview = "structured content"
    return issues, preview


def run(command: list[str], timeout: float = 10.0, call_mode: str = "read-only",
        allow: set[str] | None = None, max_tools: int = 50) -> Report:
    allow = allow or set()
    report = Report(command=command, call_mode=call_mode)
    checks = report.checks
    client: StdioClient | None = None

    try:
        client = StdioClient(command, timeout=timeout)
        hs: Handshake = client.handshake()
        report.server_name = hs.server_name
        report.server_version = hs.server_version
        report.era = hs.era
        report.protocol = hs.protocol
        server = f"{hs.server_name} {hs.server_version}".strip()
        _check(checks, "handshake", "pass",
               f"{hs.era} handshake, protocol {hs.protocol}, server {server}")

        tools = client.list_tools()
        _check(checks, "tools/list", "pass" if tools else "fail",
               f"{len(tools)} tools" if tools else "server exposes no tools")

        names = [str(t.get("name")) for t in tools]
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            _check(checks, "tools/unique", "fail", "duplicate tool names: " + ", ".join(dupes))

        for tool in tools[:max_tools]:
            name = str(tool.get("name") or "?")
            result = ToolResult(name=name, kind=classify(tool), tokens=estimate_tokens(tool))
            result.issues.extend(static_issues(tool))

            if result.tokens > 800:
                result.issues.append(_issue(
                    "warn", f"this schema costs ~{result.tokens} tokens per request",
                    "tokens"))

            args, note = synthesize_arguments(tool)
            result.arguments = args
            callable_here = True
            if note:
                result.skipped = f"arguments: {note}"
                callable_here = False
            if result.failed:
                result.skipped = result.skipped or "schema is invalid; call skipped"
                callable_here = False

            allowed = name in allow
            if call_mode == "none":
                result.skipped = result.skipped or "calls disabled (--call none)"
                callable_here = False
            elif call_mode == "read-only" and result.kind != "read-only" and not allowed:
                result.skipped = f"{result.kind} tool; not called by default"
                callable_here = False

            if callable_here:
                try:
                    res, ms = client.call_tool(name, args)
                    result.called = True
                    result.latency_ms = ms
                    issues, preview = _validate_result(name, res)
                    result.issues.extend(issues)
                    result.output = preview
                    if ms > timeout * 1000 * 0.5:
                        result.issues.append(_issue("warn", f"slow tool: {ms:.0f} ms", "latency"))
                except MCPTimeout:
                    result.issues.append(_issue("fail", f"no response in {timeout:g}s", "timeout"))
                except MCPError as exc:
                    result.issues.append(_issue("fail", str(exc), "call"))

            report.tools.append(result)

        report.stdout_noise = client.stdout_noise()
        if report.stdout_noise:
            _check(checks, "stdout", "fail",
                   "server wrote non-JSON to stdout: " + report.stdout_noise[:80])
        if len(tools) > max_tools:
            _check(checks, "tools/limit", "warn", f"only the first {max_tools} tools were probed")

        report.stderr = client.stderr_tail()
    except MCPTimeout as exc:
        report.error = f"timeout: {exc}"
    except MCPError as exc:
        report.error = str(exc)
    except Exception as exc:  # noqa: BLE001 - a crash is a result, not a traceback
        report.error = f"{type(exc).__name__}: {exc}"
    finally:
        if client is not None:
            report.stderr = report.stderr or client.stderr_tail()
            client.close()
    return report


def dumps(report: Report) -> str:
    return json.dumps(report.to_json(), indent=2, ensure_ascii=False)
