"""Human-readable and shareable renderings of a probe run."""
from __future__ import annotations

import html

from . import __version__
from .probe import Report, ToolResult

MARK = {"pass": "+", "fail": "x", "warn": "!", "skip": "-"}


def _tools_summary(n: int) -> str:
    return f"{n} tool" + ("" if n == 1 else "s")


def _kind(t: ToolResult) -> str:
    return {"read-only": "read", "write": "write", "unknown": "?"}[t.kind]


def _latency(ms: float | None) -> str:
    if ms is None:
        return "-"
    return "<1ms" if ms < 1 else f"{ms:.0f}ms"


def _cell(text: str, width: int) -> str:
    return text if len(text) <= width else text[: max(1, width - 1)] + "…"


def text_report(report: Report) -> str:
    lines: list[str] = []
    title = f"mcp-smoke {__version__}"
    lines.append(title)
    lines.append("")

    if report.error:
        lines.append(f"  x  {report.error}")
        if report.stderr:
            for line in report.stderr[-3:]:
                lines.append(f"     stderr: {line[:100]}")
        return "\n".join(lines)

    server = f"{report.server_name} {report.server_version}".strip()
    lines.append(f"  server    {server} ({report.era} / {report.protocol})")
    lines.append(f"  tools     {_tools_summary(len(report.tools))}")
    lines.append(f"  context   ~{report.tokens:,} tokens per request")
    lines.append(f"  calls     {report.call_mode}")
    lines.append("")

    for check in report.checks:
        mark = MARK.get(check["status"], "?")
        lines.append(f"  {mark} {check['id']:<12} {check['message']}")
    if report.stdout_noise:
        lines.append(f"  x  stdout       non-JSON output: {report.stdout_noise[:70]}")

    headers = ("TOOL", "KIND", "CALL", "LAT", "TOKENS", "NOTES")
    rows: list[tuple[str, str, str, str, str, str]] = []
    for t in report.tools:
        call = "ok" if t.called else ("skip" if t.skipped else "-")
        lat = _latency(t.latency_ms)
        note = t.skipped or ""
        fails = [i["message"] for i in t.issues if i["level"] == "fail"]
        warns = [i["message"] for i in t.issues if i["level"] == "warn"]
        if fails:
            note = f"FAIL {fails[0]}"
        elif warns:
            note = (note + "; " if note else "") + warns[0]
        elif t.output:
            note = t.output
        rows.append((t.name, _kind(t), call, lat, f"~{t.tokens}", note))

    if rows:
        widths = [len(h) for h in headers]
        for row in rows:
            for i, cell in enumerate(row):
                widths[i] = max(widths[i], len(cell))
        widths[5] = min(widths[5], 62)
        lines.append("")
        lines.append("  " + "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)).rstrip())
        for row in rows:
            cells = [_cell(c, widths[i]) for i, c in enumerate(row)]
            lines.append("  " + "  ".join(c.ljust(widths[i]) for i, c in enumerate(cells)).rstrip())

    lines.append("")
    failures = report.failures
    if failures:
        lines.append(f"  FAIL  {len(failures)} failure" + ("" if len(failures) == 1 else "s"))
        for i, failure in enumerate(failures, 1):
            lines.append(f"  {i}. {failure}")
    else:
        lines.append("  PASS  every check passed")
    return "\n".join(lines)


def html_report(report: Report, title: str | None = None) -> str:
    esc = html.escape
    failures = report.failures
    status = "fail" if failures else "pass"
    name = report.server_name

    rows = []
    for t in report.tools:
        call = "ok" if t.called else ("skip" if t.skipped else "-")
        lat = f"{t.latency_ms:.0f} ms" if t.latency_ms is not None else "—"
        note = t.skipped or ""
        fails = [i["message"] for i in t.issues if i["level"] == "fail"]
        warns = [i["message"] for i in t.issues if i["level"] == "warn"]
        if fails:
            note = "FAIL " + fails[0]
        elif warns:
            note = (note + " · " if note else "") + warns[0]
        elif t.output:
            note = t.output
        rows.append(
            "<tr>"
            f"<td class='name'>{esc(t.name)}</td>"
            f"<td><span class='pill'>{esc(_kind(t))}</span></td>"
            f"<td class='{ 'ok' if call == 'ok' else ('skip' if call == 'skip' else '') }'>{esc(call)}</td>"
            f"<td class='num'>{esc(lat)}</td>"
            f"<td class='num'>~{t.tokens}</td>"
            f"<td class='note'>{esc(note)}</td>"
            "</tr>"
        )

    check_rows = "".join(
        f"<li class='{esc(c['status'])}'><b>{esc(c['id'])}</b> {esc(c['message'])}</li>"
        for c in report.checks
    )
    fail_block = "".join(f"<li>{esc(f)}</li>" for f in failures) or "<li>Every check passed.</li>"

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>mcp-smoke · {esc(name)}</title>
<style>
:root{{--bg:#08090b;--panel:#0f1216;--line:#23272e;--ink:#f2f0e9;--dim:#8b9199;--acid:#d8ff4a;--hot:#ff6a45;--good:#5fd97a}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 ui-sans-serif,system-ui,sans-serif;padding:48px 20px}}
main{{max-width:920px;margin:0 auto}}
.kicker{{font:11px/1 ui-monospace,monospace;letter-spacing:.14em;text-transform:uppercase;color:var(--dim)}}
h1{{font-size:26px;margin:12px 0 4px}}h1 span{{color:var(--dim);font-weight:400}}
.badge{{display:inline-block;margin-top:14px;padding:5px 10px;border-radius:100px;font:11px ui-monospace,monospace;letter-spacing:.1em;text-transform:uppercase;border:1px solid}}
.badge.pass{{color:var(--good);border-color:#2f5c3c}}.badge.fail{{color:var(--hot);border-color:#6b3427}}
.stats{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:22px 0}}
.stat{{border:1px solid var(--line);border-radius:8px;padding:12px 14px}}.stat b{{display:block;font:26px/1.1 ui-serif,Georgia,serif}}.stat span{{font:10px ui-monospace,monospace;letter-spacing:.1em;text-transform:uppercase;color:var(--dim)}}
ul.checks{{list-style:none;padding:0;margin:0 0 22px;display:grid;gap:6px}}ul.checks li{{font-size:12px;color:var(--dim);border-left:2px solid var(--line);padding-left:10px}}ul.checks li b{{color:var(--ink);font-family:ui-monospace,monospace;font-size:10px;letter-spacing:.08em;margin-right:8px}}ul.checks li.fail{{border-color:var(--hot)}}ul.checks li.pass b{{color:var(--good)}}
table{{width:100%;border-collapse:collapse;font-size:12px}}th{{text-align:left;font:10px ui-monospace,monospace;letter-spacing:.12em;text-transform:uppercase;color:var(--dim);border-bottom:1px solid var(--line);padding:0 8px 8px}}
td{{padding:10px 8px;border-bottom:1px solid #14171c;vertical-align:top}}td.name{{font-family:ui-monospace,monospace;color:var(--ink);white-space:nowrap}}td.num{{font-family:ui-monospace,monospace;color:var(--dim);text-align:right}}td.ok{{color:var(--good)}}td.skip{{color:var(--dim)}}td.note{{color:var(--dim);max-width:360px}}td .pill{{font:9px ui-monospace,monospace;letter-spacing:.1em;border:1px solid var(--line);border-radius:3px;padding:2px 6px;color:var(--dim)}}
h2{{font:11px ui-monospace,monospace;letter-spacing:.14em;text-transform:uppercase;color:var(--dim);margin:32px 0 10px}}
ol.fails{{margin:0;padding-left:20px;color:var(--dim);font-size:13px}}footer{{margin-top:28px;color:#5d636b;font:10px ui-monospace,monospace;letter-spacing:.06em}}
</style></head><body><main>
<p class="kicker">mcp-smoke {esc(__version__)} · tool contract report</p>
<h1>{esc(name)} <span>{esc(report.server_version)}</span></h1>
<span class="badge {status}">{'failed' if failures else 'passed'}</span>
<div class="stats">
  <div class="stat"><b>{len(report.tools)}</b><span>tools</span></div>
  <div class="stat"><b>~{report.tokens:,}</b><span>context tokens</span></div>
  <div class="stat"><b>{len(failures)}</b><span>failures</span></div>
</div>
<p class="kicker">{esc(report.era)} / {esc(report.protocol)} · calls: {esc(report.call_mode)}</p>
<ul class="checks">{check_rows}</ul>
<table><thead><tr><th>Tool</th><th>Kind</th><th>Call</th><th>Lat</th><th>Tokens</th><th>Notes</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<h2>Failures</h2><ol class="fails">{fail_block}</ol>
<footer>Generated by mcp-smoke {esc(__version__)} · schema-driven, no model calls · server command: {esc(' '.join(report.command))}</footer>
</main></body></html>
"""
