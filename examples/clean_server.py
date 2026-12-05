#!/usr/bin/env python3
"""A healthy MCP server: two read-only tools, no schema defects."""
from __future__ import annotations

import json
import sys

TOOLS = [
    {
        "name": "echo",
        "description": "Return the text you send, unchanged.",
        "annotations": {"readOnlyHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {"message": {"type": "string", "description": "Text to echo"}},
            "required": ["message"],
        },
    },
    {
        "name": "get_time",
        "description": "Return the server's current time in UTC.",
        "annotations": {"readOnlyHint": True},
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
]


def main() -> None:
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        method, mid = msg.get("method"), msg.get("id")
        if method == "initialize":
            out = {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "clean-mcp", "version": "1.0.0"},
            }
        elif method == "tools/list":
            out = {"tools": TOOLS}
        elif method == "tools/call":
            params = msg.get("params") or {}
            if params.get("name") == "echo":
                text = str((params.get("arguments") or {}).get("message", ""))
                out = {"content": [{"type": "text", "text": text}]}
            elif params.get("name") == "get_time":
                out = {"content": [{"type": "text", "text": "2026-01-01T00:00:00Z"}]}
            else:
                out = {"content": [{"type": "text", "text": "unknown tool"}], "isError": True}
        elif mid is not None:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid,
                                         "error": {"code": -32601, "message": "not found"}}) + "\n")
            sys.stdout.flush()
            continue
        else:
            continue
        if mid is not None:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": out}) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
