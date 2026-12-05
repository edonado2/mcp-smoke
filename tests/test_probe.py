from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from mcp_smoke.probe import classify, run

ROOT = Path(__file__).resolve().parent.parent
DEMO = [sys.executable, str(ROOT / "examples" / "demo_server.py")]
CLEAN = [sys.executable, str(ROOT / "examples" / "clean_server.py")]
MODERN = [sys.executable, str(ROOT / "examples" / "modern_server.py")]


def test_clean_server_passes_and_calls_every_read_only_tool():
    report = run(CLEAN, timeout=5)
    assert report.ok, report.failures
    assert [t.name for t in report.tools] == ["echo", "get_time"]
    assert all(t.called for t in report.tools)
    assert report.era == "legacy"
    assert report.protocol == "2025-06-18"
    assert report.tokens > 0


def test_modern_protocol_is_detected_without_initialize():
    report = run(MODERN, timeout=5)
    assert report.ok, report.failures
    assert report.era == "modern"
    assert report.protocol == "2026-07-28"
    assert report.server_name == "modern-mcp"
    assert report.tools[0].called


def test_demo_server_finds_the_schema_defect():
    report = run(DEMO, timeout=5)
    assert not report.ok
    broken = next(t for t in report.tools if t.name == "broken_search")
    assert broken.failed
    assert "limit" in broken.issues[0]["message"]
    assert not broken.called


def test_destructive_tool_is_never_called_by_default():
    report = run(DEMO, timeout=5)
    note = next(t for t in report.tools if t.name == "save_note")
    assert note.kind == "write"
    assert not note.called
    assert "not called" in (note.skipped or "")


def test_allow_calls_a_write_tool_explicitly():
    report = run(DEMO, timeout=5, allow={"save_note"})
    note = next(t for t in report.tools if t.name == "save_note")
    assert note.called and note.latency_ms is not None


def test_call_none_still_checks_schemas():
    report = run(DEMO, timeout=5, call_mode="none")
    assert not any(t.called for t in report.tools)
    assert not report.ok


def test_classify_prefers_annotations_then_names():
    assert classify({"name": "delete_all", "annotations": {}}) == "write"
    assert classify({"name": "list_files"}) == "read-only"
    assert classify({"name": "frobnicate"}) == "unknown"
    assert classify({"name": "delete_all", "annotations": {"readOnlyHint": True}}) == "read-only"


def _cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "mcp_smoke", *args],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )


def test_cli_exit_codes_and_json():
    ok = _cli("--json", "--", *CLEAN)
    assert ok.returncode == 0, ok.stderr
    payload = json.loads(ok.stdout)
    assert payload["ok"] is True and payload["toolCount"] == 2

    bad = _cli("--quiet", "--", *DEMO)
    assert bad.returncode == 1
    assert "FAIL" in bad.stdout

    usage = _cli()
    assert usage.returncode == 2
    assert "no server command" in usage.stderr


def test_cli_html_report(tmp_path):
    out = tmp_path / "report.html"
    res = _cli("--html", str(out), "--", *DEMO)
    assert res.returncode == 1
    text = out.read_text(encoding="utf-8")
    assert "broken_search" in text and "mcp-smoke" in text
