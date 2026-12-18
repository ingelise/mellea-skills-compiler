"""Deterministic fake model: a pure function of the request body.

Structured requests (Ollama ``format`` = JSON schema) get a minimal valid instance;
judge requests get "yes"; everything else gets a fixed sentence. Being stateless, the
reply does not depend on call order, so both runtimes (and threads) see the same model.
"""

from __future__ import annotations

import json
from typing import Any, Dict


def instance(schema: Dict[str, Any], root: Dict[str, Any], depth: int = 0) -> Any:
    if "$ref" in schema:
        node = root
        for part in schema["$ref"].lstrip("#/").split("/"):
            node = node[part]
        return instance(node, root, depth)
    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        return schema["enum"][0]
    for key in ("anyOf", "oneOf"):
        if key in schema:
            options = [o for o in schema[key] if o.get("type") != "null"] or schema[key]
            return instance(options[0], root, depth)
    if "allOf" in schema:
        return instance(schema["allOf"][0], root, depth)
    t = schema.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), t[0])
    if t == "object" or "properties" in schema:
        props = schema.get("properties", {})
        return {k: instance(v, root, depth + 1) for k, v in props.items()}
    if t == "array":
        n = max(schema.get("minItems", 0), 1 if depth < 3 else 0)
        return [instance(schema.get("items", {}), root, depth + 1) for _ in range(n)]
    if t == "integer":
        return max(schema.get("minimum", 0), 1)
    if t == "number":
        return max(schema.get("minimum", 0), 1.0)
    if t == "boolean":
        return False
    if t == "null":
        return None
    return schema.get("default", "sample")


def respond(body: Dict[str, Any]) -> str:
    fmt = body.get("format")
    if fmt is None:  # OpenAI-compatible structured output
        fmt = ((body.get("response_format") or {}).get("json_schema") or {}).get("schema")
    if isinstance(fmt, dict):
        return json.dumps(instance(fmt, fmt))
    last = (body.get("messages") or [{}])[-1].get("content", "")
    if "requirement" in last.lower() and "yes" in last.lower() and "no" in last.lower():
        return "yes"
    return "A deterministic reply."
