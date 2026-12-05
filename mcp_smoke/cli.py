"""Command line entry point: mcp-smoke [options] -- <server command>."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .probe import dumps, run
from .report import html_report, text_report

DESCRIPTION = """Smoke-test an MCP server the way an agent will use it.

Starts the server over stdio, negotiates the protocol, prices its tool
schemas in context tokens, and calls every read-only tool with schema-derived
arguments. Destructive tools are never called unless you allow them.

  mcp-smoke -- python my_server.py
  mcp-smoke --call none --json -- npx -y @modelcontextprotocol/server-everything
"""


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mcp-smoke",
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Exit codes: 0 pass, 1 checks failed, 2 could not run the server.",
    )
    p.add_argument("--version", action="version", version=f"mcp-smoke {__version__}")
    p.add_argument("--timeout", type=float, default=10.0, metavar="SECONDS",
                   help="per-request timeout (default: 10)")
    p.add_argument("--call", choices=("read-only", "all", "none"), default="read-only",
                   help="which tools to invoke (default: read-only)")
    p.add_argument("--allow", action="append", default=[], metavar="TOOL",
                   help="call this tool even if it is not annotated read-only (repeatable)")
    p.add_argument("--max-tools", type=int, default=50, metavar="N",
                   help="probe at most N tools (default: 50)")
    p.add_argument("--json", action="store_true", help="print one JSON document")
    p.add_argument("--html", metavar="PATH", help="write a self-contained HTML report")
    p.add_argument("--quiet", action="store_true", help="print only the verdict line")
    p.add_argument("--ascii", action="store_true", help="ASCII-only output (no check marks)")
    return p


def split_argv(argv: list[str]) -> tuple[list[str], list[str]]:
    if "--" in argv:
        i = argv.index("--")
        return argv[:i], argv[i + 1:]
    return argv, []


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass

    opts, command = split_argv(argv)
    parser = build_parser()
    args = parser.parse_args(opts)

    if not command:
        parser.print_usage(sys.stderr)
        print("mcp-smoke: error: no server command. Put it after --, e.g. "
              "mcp-smoke -- python server.py", file=sys.stderr)
        return 2

    report = run(
        command,
        timeout=args.timeout,
        call_mode=args.call,
        allow={name for name in args.allow},
        max_tools=args.max_tools,
    )

    if args.json:
        print(dumps(report))
    elif args.quiet:
        if report.error:
            print(f"ERROR {report.error[:140]}")
        else:
            verdict = "PASS" if report.ok else "FAIL"
            print(f"{verdict} {len(report.failures)} failure(s) · {len(report.tools)} tools · "
                  f"~{report.tokens} tokens")
    else:
        text = text_report(report)
        if args.ascii:
            text = text.replace("✓", "+").replace("✗", "x")
        print(text)

    if args.html:
        out = Path(args.html)
        out.write_text(html_report(report), encoding="utf-8")
        if not args.json:
            print(f"report: {out}", file=sys.stderr)

    if report.error:
        return 2
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
