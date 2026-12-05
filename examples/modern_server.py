#!/usr/bin/env python3
"""A minimal server on the current protocol era (server/discover)."""
from __future__ import annotations

import json
import sys

TOOLS = [
    {
        "name": "lookup",
        "description": "Look up a term in the glossary.",
        "annotations": {"readOnlyHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {"term": {"type": "string", "description": "Term to look up"}},
            "required": ["term"],
        },
    }
]


def main() -> None:
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        method, mid = msg.get("method"), msg.get("id")
        if method == "server/discover":
            out = {
                "resultType": "complete",
                "supportedVersions": ["2026-07-28"],
                "capabilities": {"tools": {}},
                "_meta": {"io.modelcontextprotocol/serverInfo":
                          {"name": "modern-mcp", "version": "2.0.0"}},
                "ttlMs": 0,
                "cacheScope": "private",
            }
        elif method == "tools/list":
            meta = (msg.get("params") or {}).get("_meta") or {}
            if meta.get("io.modelcontextprotocol/protocolVersion") != "2026-07-28":
                sys.stdout.write(json.dumps({
                    "jsonrpc": "2.0", "id": mid,
                    "error": {"code": -32602, "message": "missing per-request protocol metadata"},
                }) + "\n")
                sys.stdout.flush()
                continue
            out = {"resultType": "complete", "tools": TOOLS}
        elif method == "tools/call":
            term = (msg.get("params") or {}).get("arguments", {}).get("term", "")
            out = {
                "resultType": "complete",
                "content": [{"type": "text", "text": f"definition of {term}"}],
            }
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
