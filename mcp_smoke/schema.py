"""JSON Schema inspection and deterministic argument synthesis.

The point is to exercise a tool the way a model would: valid, minimal and
predictable arguments -- without an LLM in the loop and without guessing.
"""
from __future__ import annotations

import json
import re
from typing import Any

MAX_DEPTH = 8
STRING_FORMATS = {
    "date": "2026-01-01",
    "date-time": "2026-01-01T00:00:00Z",
    "time": "12:00:00Z",
    "email": "probe@example.com",
    "uri": "https://example.com",
    "url": "https://example.com",
    "uuid": "00000000-0000-4000-8000-000000000000",
    "ipv4": "127.0.0.1",
}
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
TYPE_KEYS = ("type", "enum", "const", "anyOf", "oneOf", "allOf", "$ref")


class SynthError(Exception):
    """No safe, valid argument can be generated for this schema."""


def estimate_tokens(payload: Any) -> int:
    """Cheap, stable estimate: compact JSON characters / 4.

    This is what a client pays in context to advertise the tool on every
    request. It is an estimate, not a tokenizer run.
    """
    text = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    return max(1, len(text) // 4)


def _issue(level: str, message: str, code: str = "schema") -> dict:
    return {"level": level, "code": code, "message": message}


def _resolve_ref(root: dict, ref: str) -> dict:
    if not ref.startswith("#/"):
        raise SynthError(f"remote $ref not supported: {ref}")
    node: Any = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            raise SynthError(f"unresolvable $ref: {ref}")
        node = node[part]
    if not isinstance(node, dict):
        raise SynthError(f"$ref does not point at a schema: {ref}")
    return node


def _types(schema: dict) -> list[str]:
    t = schema.get("type")
    if isinstance(t, str):
        return [t]
    if isinstance(t, list):
        return [x for x in t if isinstance(x, str)]
    return []


def _merge_all_of(schema: dict, root: dict) -> dict:
    merged: dict = {"type": "object", "properties": {}, "required": []}
    for sub in schema.get("allOf") or []:
        if not isinstance(sub, dict):
            continue
        if "$ref" in sub:
            sub = _resolve_ref(root, sub["$ref"])
        merged["properties"].update(sub.get("properties") or {})
        merged["required"].extend(sub.get("required") or [])
    merged["properties"].update(schema.get("properties") or {})
    merged["required"].extend(schema.get("required") or [])
    return merged


def sample_value(schema: Any, root: dict, depth: int = 0) -> Any:
    """Return one deterministic, schema-valid value."""
    if depth > MAX_DEPTH:
        raise SynthError("schema nests too deeply")
    if not isinstance(schema, dict):
        raise SynthError("schema is not an object")
    if "$ref" in schema:
        return sample_value(_resolve_ref(root, str(schema["$ref"])), root, depth + 1)
    if "allOf" in schema:
        return sample_value(_merge_all_of(schema, root), root, depth + 1)

    if "const" in schema:
        return schema["const"]
    for key in ("examples", "example"):
        value = schema.get(key)
        if isinstance(value, list) and value:
            return value[0]
        if value is not None and not isinstance(value, list):
            return value
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        return enum[0]
    if "default" in schema:
        return schema["default"]

    for key in ("oneOf", "anyOf"):
        branches = schema.get(key)
        if isinstance(branches, list):
            for branch in branches:
                try:
                    return sample_value(branch, root, depth + 1)
                except SynthError:
                    continue
            raise SynthError(f"no usable {key} branch")

    kinds = [k for k in _types(schema) if k != "null"]
    if not kinds:
        if "properties" in schema:
            kinds = ["object"]
        else:
            raise SynthError("no type declared")

    kind = kinds[0]
    if kind == "string":
        if "pattern" in schema:
            raise SynthError("regex-constrained string: no safe sample (skipped)")
        fmt = schema.get("format")
        if fmt in STRING_FORMATS:
            return STRING_FORMATS[fmt]
        length = schema.get("minLength")
        if isinstance(length, int) and length > 10:
            return "m" * min(length, 64)
        return "mcp-smoke"
    if kind in ("integer", "number"):
        low = schema.get("minimum")
        if isinstance(low, (int, float)):
            value = low
        else:
            exclusive = schema.get("exclusiveMinimum")
            value = exclusive + 1 if isinstance(exclusive, (int, float)) else 1
        high = schema.get("maximum")
        if isinstance(high, (int, float)) and value > high:
            value = high
        return int(value) if kind == "integer" else value
    if kind == "boolean":
        return False
    if kind == "array":
        items = schema.get("items")
        if isinstance(items, list):
            items = items[0] if items else {}
        try:
            item = sample_value(items, root, depth + 1) if items else "item"
        except SynthError:
            item = "item"
        count = schema.get("minItems")
        count = count if isinstance(count, int) else 1
        return [item] * max(1, min(count, 3))
    if kind == "object":
        props = schema.get("properties") or {}
        required = schema.get("required") or []
        if not isinstance(props, dict):
            raise SynthError("properties is not an object")
        out: dict = {}
        for key in required:
            if key not in props:
                raise SynthError(f"required property {key!r} is not declared")
            out[key] = sample_value(props[key], root, depth + 1)
        return out
    if kind == "null":
        return None
    raise SynthError(f"unsupported type: {kind}")


def synthesize_arguments(tool: dict) -> tuple[dict, str | None]:
    """Build the smallest valid argument object for a tool.

    Returns (arguments, note). The note explains a refusal instead of hiding it.
    """
    schema = tool.get("inputSchema")
    if not isinstance(schema, dict):
        return {}, "no inputSchema"
    try:
        value = sample_value(schema, schema)
    except SynthError as exc:
        return {}, str(exc)
    if not isinstance(value, dict):
        return {}, "inputSchema did not describe an object"
    return value, None


def static_issues(tool: dict) -> list[dict]:
    """Schema and metadata problems that do not need a call to find."""
    issues: list[dict] = []
    name = tool.get("name")
    if not isinstance(name, str) or not name:
        issues.append(_issue("fail", "tool has no name", "name"))
        name = "?"

    desc = tool.get("description")
    if not isinstance(desc, str) or len(desc.strip()) < 8:
        issues.append(_issue(
            "warn", "no usable description; a model cannot tell when to use it",
            "description"))

    schema = tool.get("inputSchema")
    if not isinstance(schema, dict):
        issues.append(_issue("fail", "inputSchema is missing"))
        return issues
    kinds = _types(schema)
    if kinds and "object" not in kinds:
        issues.append(_issue("fail", 'inputSchema type is not "object"'))
    if "object" not in kinds and "properties" not in schema:
        issues.append(_issue("fail", "inputSchema declares no object and no properties"))

    props = schema.get("properties")
    if props is not None and not isinstance(props, dict):
        issues.append(_issue("fail", "properties is not an object"))
        props = None
    required = schema.get("required")
    if required is not None:
        if not isinstance(required, list) or not all(isinstance(r, str) for r in required):
            issues.append(_issue("fail", "required is not a list of names"))
        else:
            missing = [r for r in required if isinstance(props, dict) and r not in props]
            if missing:
                issues.append(_issue(
                    "fail", "required argument not declared in properties: " + ", ".join(missing)))
    if isinstance(props, dict):
        for key, sub in props.items():
            if not isinstance(sub, dict):
                issues.append(_issue("warn", f"property {key} is not a schema"))
                continue
            if not any(k in sub for k in TYPE_KEYS):
                issues.append(_issue("warn", f"property {key} has no type"))

    annotations = tool.get("annotations")
    if isinstance(annotations, dict):
        if annotations.get("readOnlyHint") is True and annotations.get("destructiveHint") is True:
            issues.append(_issue(
                "fail", "annotations claim both readOnlyHint and destructiveHint",
                "annotations"))

    if not isinstance(name, str) or not NAME_RE.match(name):
        issues.append(_issue("fail", "name is not a safe tool identifier", "name"))
    return issues
