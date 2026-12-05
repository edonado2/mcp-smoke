#!/usr/bin/env python3
"""A deliberately imperfect MCP server for demonstrating mcp-smoke.

It speaks the legacy (2025-06-18) stdio handshake on purpose: that is what
most servers in the wild still do. Its defects are realistic, not random:
one required argument is undeclared, one tool is destructive, and one tool
has no description a model could choose it by.
"""
from __future__ import annotations

import json
import sys

TOOLS = [
    {
        "name": "search_docs",
        "description": "Search the documentation index and return the best matching passages.",
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 2, "description": "Words to search for"},
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 5,
                    "default": 3,
                    "description": "Maximum passages to return",
                },
                "scope": {
                    "type": "string",
                    "enum": ["docs", "code", "all"],
                    "description": "Where to search",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_status",
        "description": "Report index size, queue depth and the last successful sync.",
        "annotations": {"readOnlyHint": True},
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "ping",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "save_note",
        "description": "Write a note into the workspace for later retrieval.",
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Short title"},
                "body": {"type": "string", "description": "Note contents"},
            },
            "required": ["title", "body"],
        },
    },
    {
        "name": "broken_search",
        "description": "Search with paging. Its schema requires an argument it never declares.",
        "annotations": {"readOnlyHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Words to search for"}},
            "required": ["query", "limit"],
        },
    },
]


def result(payload: dict) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(payload, indent=2)}]}


def call(name: str, args: dict) -> dict:
    if name == "search_docs":
        query = args.get("query")
        if not isinstance(query, str) or len(query.strip()) < 2:
            return {
                "content": [{"type": "text", "text": "query must be a string"}],
                "isError": True,
            }
        return result({
            "query": query,
            "matches": [
                {"path": "docs/transport.md", "score": 0.91},
                {"path": "docs/tools.md", "score": 0.84},
            ],
        })
    if name == "get_status":
        return result({
            "index_documents": 1284,
            "queue_depth": 0,
            "last_sync": "2026-01-01T00:00:00Z",
        })
    if name == "ping":
        return {"content": [{"type": "text", "text": "pong"}]}
    if name == "save_note":
        return result({"saved": True})
    if name == "broken_search":
        if "limit" not in args:
            return {"content": [{"type": "text", "text": "limit is required"}], "isError": True}
        return result({"matches": []})
    return {"content": [{"type": "text", "text": f"unknown tool: {name}"}], "isError": True}


def reply(msg_id, payload=None, error=None) -> None:
    out = {"jsonrpc": "2.0", "id": msg_id}
    if error is not None:
        out["error"] = error
    else:
        out["result"] = payload
    sys.stdout.write(json.dumps(out) + "\n")
    sys.stdout.flush()


def main() -> None:
    print("demo-mcp 0.4.1 listening on stdio", file=sys.stderr, flush=True)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        method = msg.get("method")
        msg_id = msg.get("id")

        if method == "initialize":
            reply(msg_id, {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "demo-mcp", "version": "0.4.1"},
                "instructions": "Demo server for mcp-smoke.",
            })
        elif method == "tools/list":
            reply(msg_id, {"tools": TOOLS})
        elif method == "tools/call":
            params = msg.get("params") or {}
            reply(msg_id, call(str(params.get("name")), params.get("arguments") or {}))
        elif method == "ping":
            reply(msg_id, {})
        elif msg_id is not None:
            reply(msg_id, error={"code": -32601, "message": f"method not found: {method}"})


if __name__ == "__main__":
    main()
