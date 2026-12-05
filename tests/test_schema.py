from __future__ import annotations

import pytest

from mcp_smoke.schema import (
    SynthError,
    estimate_tokens,
    sample_value,
    static_issues,
    synthesize_arguments,
)


def test_enum_and_const_are_preferred():
    assert sample_value({"type": "string", "enum": ["fast", "slow"]}, {}) == "fast"
    assert sample_value({"const": 42}, {}) == 42


def test_examples_beat_defaults():
    schema = {"type": "integer", "examples": [7], "default": 1}
    assert sample_value(schema, {}) == 7


def test_minimum_is_respected():
    assert sample_value({"type": "integer", "minimum": 3}, {}) == 3
    assert sample_value({"type": "number", "exclusiveMinimum": 0}, {}) == 1


def test_nested_object_only_fills_required():
    schema = {
        "type": "object",
        "properties": {
            "where": {
                "type": "object",
                "properties": {"city": {"type": "string"}, "zip": {"type": "string"}},
                "required": ["city"],
            },
            "note": {"type": "string"},
        },
        "required": ["where"],
    }
    assert sample_value(schema, {}) == {"where": {"city": "mcp-smoke"}}


def test_arrays_get_one_item():
    schema = {"type": "array", "items": {"type": "integer", "minimum": 2}, "minItems": 2}
    assert sample_value(schema, {}) == [2, 2]


def test_refs_resolve():
    root = {
        "type": "object",
        "properties": {"q": {"$ref": "#/$defs/Query"}},
        "required": ["q"],
        "$defs": {"Query": {"type": "string", "enum": ["refs-work"]}},
    }
    assert sample_value(root, root) == {"q": "refs-work"}


def test_pattern_is_refused_not_guessed():
    with pytest.raises(SynthError):
        sample_value({"type": "string", "pattern": "^[A-Z]{3}$"}, {})


def test_undeclared_required_argument_is_a_failure():
    tool = {
        "name": "broken",
        "description": "A tool with a real-world schema defect.",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query", "limit"],
        },
    }
    codes = [i for i in static_issues(tool) if i["level"] == "fail"]
    assert codes and "limit" in codes[0]["message"]


def test_contradictory_annotations_fail():
    tool = {
        "name": "odd",
        "description": "Claims to be both safe and destructive.",
        "annotations": {"readOnlyHint": True, "destructiveHint": True},
        "inputSchema": {"type": "object", "properties": {}},
    }
    assert any("readOnlyHint" in i["message"] for i in static_issues(tool) if i["level"] == "fail")


def test_missing_description_warns_not_fails():
    tool = {"name": "x", "inputSchema": {"type": "object", "properties": {}}}
    issues = static_issues(tool)
    assert issues and all(i["level"] == "warn" for i in issues)


def test_tokens_grow_with_schema():
    small = estimate_tokens({"name": "a", "description": "b"})
    large = estimate_tokens({"name": "a", "description": "b" * 4000})
    assert large > small


def test_no_arguments_tool():
    args, note = synthesize_arguments({
        "name": "status",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    })
    assert args == {} and note is None
