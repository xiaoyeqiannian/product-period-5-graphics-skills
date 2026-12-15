#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
final_check.py — validate result.json against the case's output_contract.

Dependency-free. The platform grades result.json by (a) real case_id equal to
the case manifest's case_id and (b) all mandatory output_contract fields present
with matching JSON types. This script reproduces that check so the runtime agent
can verify before finalizing.

Usage:
    python3 final_check.py --case /input/case.json --result /app/output/result.json
    # or positional:
    python3 final_check.py /input/case.json /app/output/result.json

Exit codes:
    0 = pass (all mandatory fields present and typed correctly)
    1 = fail (missing/mistyped/mismatched; fix before finalizing)
    2 = a file is missing or unparseable
"""
import argparse
import json
import re
import sys

TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: type(v) is bool,
    "integer": lambda v: (type(v) is int) or (type(v) is float and v.is_integer()),
    "number": lambda v: type(v) in (int, float) and not isinstance(v, bool),
    "null": lambda v: v is None,
}


def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def shape(contract):
    """Normalize output_contract into a JSON-Schema-like dict, or None."""
    if isinstance(contract, bool):
        return contract
    if isinstance(contract, dict):
        markers = {"properties", "$schema", "$ref", "required", "additionalProperties",
                   "allOf", "anyOf", "oneOf", "const", "enum", "type", "fields"}
        if markers.intersection(contract):
            return contract
        if contract and all(isinstance(v, str) and v in TYPES for v in contract.values()):
            # flat {field: type}
            return {"required": list(contract),
                    "properties": {k: {"type": v} for k, v in contract.items()}}
        return None
    if isinstance(contract, list) and contract:
        if all(isinstance(k, str) and re.fullmatch(r"[\w.-]+", k) for k in contract):
            return {"required": contract}
        if all(isinstance(r, dict) and isinstance(r.get("name"), str) for r in contract):
            return {"properties": {r["name"]: {"type": r["type"]} for r in contract
                                   if isinstance(r.get("type"), str) and r["type"] in TYPES},
                    "required": [r["name"] for r in contract if r.get("required") is True]}
    return None


def check_schema(value, schema, at, errors, manual):
    if schema is False:
        errors.append(f"{at}: a false schema rejects this value")
        return
    if schema is True or not isinstance(schema, dict):
        if schema is not True:
            manual.append(f"{at}: review an unrecognized schema node")
        return
    types = schema.get("type")
    if isinstance(types, str):
        types = [types]
    if isinstance(types, list) and types and all(isinstance(t, str) and t in TYPES for t in types):
        if not any(TYPES[t](value) for t in types):
            errors.append(f"{at}: expected {' or '.join(types)}, got {type(value).__name__}")
            return
    if isinstance(schema.get("enum"), list):
        if not any(value == item for item in schema["enum"]):
            errors.append(f"{at}: outside the allowed values")
    if "const" in schema and value != schema["const"]:
        errors.append(f"{at}: does not match the required constant")
    for kw in ("allOf", "anyOf", "oneOf"):
        branches = schema.get(kw)
        if isinstance(branches, list):
            results = []
            for b in branches:
                e, m = [], []
                check_schema(value, b, at, e, m)
                if kw == "allOf":
                    errors.extend(e)
                manual.extend(m)
                results.append((not e, m))
            if kw == "anyOf" and not any(ok for ok, _ in results):
                errors.append(f"{at}: no anyOf branch passed")
            if kw == "oneOf" and sum(1 for ok, _ in results if ok) != 1:
                errors.append(f"{at}: oneOf must match exactly one branch")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        if not isinstance(props, dict):
            props = {}
        for key in schema.get("required", []) if isinstance(schema.get("required"), list) else []:
            if isinstance(key, str) and key not in value:
                errors.append(f"{at}.{key}: required field missing")
        for key, item in value.items():
            if key in props:
                check_schema(item, props[key], f"{at}.{key}", errors, manual)
            elif isinstance(schema.get("additionalProperties"), dict):
                check_schema(item, schema["additionalProperties"], f"{at}.{key}", errors, manual)
    elif isinstance(value, list):
        items = schema.get("items", True)
        if isinstance(items, dict):
            for i, item in enumerate(value):
                check_schema(item, items, f"{at}[{i}]", errors, manual)
        if isinstance(schema.get("minItems"), int) and len(value) < schema["minItems"]:
            errors.append(f"{at}: below minItems")
    elif isinstance(value, str):
        if isinstance(schema.get("minLength"), int) and len(value) < schema["minLength"]:
            errors.append(f"{at}: below minLength")
        if isinstance(schema.get("pattern"), str):
            try:
                if not re.search(schema["pattern"], value):
                    errors.append(f"{at}: string fails the contract pattern")
            except re.error:
                manual.append(f"{at}: pattern needs a compatible regex engine")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(schema.get("minimum"), (int, float)) and value < schema["minimum"]:
            errors.append(f"{at}: below minimum")
        if isinstance(schema.get("maximum"), (int, float)) and value > schema["maximum"]:
            errors.append(f"{at}: above maximum")


def audit(case, result):
    errors, manual = [], []
    if not isinstance(case, dict) or not isinstance(result, dict):
        return {"status": "fail", "errors": ["case and result must be JSON objects"], "manual_checks": manual}
    if "case_id" not in case:
        manual.append("case manifest has no case_id; copy the real case id into result.json")
    elif "case_id" not in result or case["case_id"] != result["case_id"]:
        errors.append("result.case_id does not match the case manifest case_id")
    schema = shape(case.get("output_contract"))
    if schema is None:
        manual.append("Review the original output_contract to establish its required fields; none enforced here.")
    elif isinstance(schema, dict) or isinstance(schema, bool):
        check_schema(result, schema, "result", errors, manual)
    return {
        "status": "fail" if errors else ("review" if manual else "pass"),
        "errors": list(dict.fromkeys(errors)),
        "manual_checks": list(dict.fromkeys(manual)),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case")
    ap.add_argument("--result")
    ap.add_argument("positional", nargs="*")
    args = ap.parse_args()
    case_path = args.case
    result_path = args.result
    if case_path is None and len(args.positional) >= 1:
        case_path = args.positional[0]
    if result_path is None and len(args.positional) >= 2:
        result_path = args.positional[1]
    if not case_path or not result_path:
        print("usage: final_check.py --case CASE.json --result result.json", file=sys.stderr)
        return 2
    try:
        case = load_json(case_path)
    except (OSError, ValueError) as e:
        print(json.dumps({"status": "fail", "errors": [f"case unreadable: {e}"]}, ensure_ascii=False))
        return 2
    try:
        result = load_json(result_path)
    except (OSError, ValueError) as e:
        print(json.dumps({"status": "fail", "errors": [f"result unreadable: {e}"]}, ensure_ascii=False))
        return 2
    report = audit(case, result)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["status"] == "fail" else 0


if __name__ == "__main__":
    raise SystemExit(main())