#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""final_check.py — 交付前自校验：result.json 必须满足 case.json 的 output_contract。

用法（测试 AI 在交付前运行）：
    python3 scripts/final_check.py --case /app/input/case.json \
        --result /app/output/result.json [--output-root /app/output]

校验内容：
  1. result.case_id == case.case_id（否则 output_coverage 直接丢失）；
  2. result 满足 case.output_contract（JSON Schema 子集：type/required/properties/
     items/enum/const/allOf/anyOf/oneOf/additionalProperties/min*/max*/pattern）；
  3. 声明/约定的产物文件真实存在（figure.svg/pdf/png、figure_info.json、result.json）。

规范契约里没有的必填字段时，缺失字段会逐条列出——把它们从 figure_info.json
的对应数值补进 result.json 再重跑本脚本，直至 status=pass。禁止把 case_id 写成
runtime-assigned 之类占位符。
"""
import argparse
import json
import re
import sys
from pathlib import Path


TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: type(v) is bool,
    "integer": lambda v: type(v) is bool or (isinstance(v, (int, float)) and float(v).is_integer()),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "null": lambda v: v is None,
}


def load_json(path, what):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception as e:
        return {"__load_error__": "%s: %s" % (what, e)}


def check_schema(value, schema, path, errors):
    if schema is True or schema is None or not isinstance(schema, dict):
        return
    if schema is False:
        errors.append("%s: rejected by false schema" % path)
        return
    types = schema.get("type")
    if isinstance(types, str):
        types = [types]
    if isinstance(types, list) and types:
        ok = []
        for t in types:
            fn = TYPES.get(t)
            if fn:
                ok.append(fn(value))
        if not any(ok):
            errors.append("%s: expected type %s" % (path, "/".join(types)))
            return
    if isinstance(schema.get("enum"), list) and not any(value == x for x in schema["enum"]):
        errors.append("%s: not in allowed enum" % path)
    if "const" in schema and value != schema["const"]:
        errors.append("%s: != const" % path)
    for kw in ("allOf", "anyOf", "oneOf"):
        branches = schema.get(kw)
        if isinstance(branches, list):
            outcomes = []
            for b in branches:
                sub = []
                check_schema(value, b, path, sub)
                outcomes.append(not sub)
            if kw == "allOf" and not all(outcomes):
                errors.append("%s: allOf branch failed" % path)
            if kw == "anyOf" and not any(outcomes):
                errors.append("%s: no anyOf branch passed" % path)
            if kw == "oneOf" and sum(outcomes) != 1:
                errors.append("%s: oneOf needs exactly one branch" % path)

    if isinstance(value, dict):
        if schema.get("additionalProperties") is False and isinstance(schema.get("properties"), dict):
            allowed = set(schema["properties"].keys())
            for k in value.keys():
                if k not in allowed:
                    errors.append("%s.%s: extra key not allowed by contract" % (path, k))
        for key in (schema.get("required") if isinstance(schema.get("required"), list) else []):
            if isinstance(key, str) and key not in value:
                errors.append("%s.%s: required field missing" % (path, key))
        props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
        for k, v in value.items():
            if k in props:
                check_schema(v, props[k], "%s.%s" % (path, k), errors)
            elif schema.get("additionalProperties") not in (None, True, False):
                check_schema(v, schema["additionalProperties"], "%s.%s" % (path, k), errors)
        check_bounds(len(value), schema, "minProperties", "maxProperties", path, errors)
    elif isinstance(value, list):
        items = schema.get("items", True)
        for i, v in enumerate(value):
            check_schema(v, items, "%s[%d]" % (path, i), errors)
        check_bounds(len(value), schema, "minItems", "maxItems", path, errors)
    elif isinstance(value, str):
        check_bounds(len(value), schema, "minLength", "maxLength", path, errors)
        pat = schema.get("pattern")
        if isinstance(pat, str):
            try:
                if not re.search(pat, value):
                    errors.append("%s: fails pattern" % path)
            except re.error:
                pass
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        for kw, bad in (("minimum", lambda: value < schema["minimum"]),
                        ("maximum", lambda: value > schema["maximum"]),
                        ("exclusiveMinimum", lambda: value <= schema["exclusiveMinimum"]),
                        ("exclusiveMaximum", lambda: value >= schema["exclusiveMaximum"])):
            if isinstance(schema.get(kw), (int, float)) and bad():
                errors.append("%s: fails %s" % (path, kw))


def check_bounds(n, schema, lo, hi, path, errors):
    if isinstance(schema.get(lo), int) and n < schema[lo]:
        errors.append("%s: below %s" % (path, lo))
    if isinstance(schema.get(hi), int) and n > schema[hi]:
        errors.append("%s: above %s" % (path, hi))


def required_fields(contract):
    """从契约抽必填字段名（供缺失提示用）。"""
    if not isinstance(contract, dict):
        return []
    req = list(contract.get("required") or [])
    if isinstance(contract.get("fields"), list):
        for f in contract["fields"]:
            if isinstance(f, dict) and f.get("required") is True and isinstance(f.get("name"), str):
                if f["name"] not in req:
                    req.append(f["name"])
    return [x for x in req if isinstance(x, str)]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--output-root", default=None)
    args = ap.parse_args()

    case = load_json(args.case, "case")
    result = load_json(args.result, "result")
    errors = []
    manual = []

    if "__load_error__" in case:
        errors.append(case["__load_error__"])
    if "__load_error__" in result:
        errors.append(result["__load_error__"])

    if isinstance(case, dict) and isinstance(result, dict):
        if "case_id" in case:
            if result.get("case_id") != case["case_id"]:
                errors.append("result.case_id %r != case.case_id %r"
                              % (result.get("case_id"), case["case_id"]))
        contract = case.get("output_contract") or case.get("contract")
        if isinstance(contract, dict):
            check_schema(result, contract, "result", errors)
        elif isinstance(contract, list):
            for name in [x for x in contract if isinstance(x, str)]:
                if name not in result:
                    errors.append("result.%s: required field missing" % name)
        rq = required_fields(contract) if isinstance(contract, dict) else []
        for name in rq:
            if name not in result:
                errors.append("result.%s: required field missing (fill from figure_info.json)" % name)
    else:
        errors.append("case 与 result 都必须是 JSON 对象")

    # 产物存在性
    if args.output_root:
        root = Path(args.output_root)
        for f in ("figure.svg", "figure.pdf", "figure.png", "figure_info.json", "result.json"):
            if not (root / f).is_file() or (root / f).stat().st_size == 0:
                errors.append("output/%s: missing or empty" % f)

    status = "fail" if errors else ("review" if manual else "pass")
    print(json.dumps({"status": status,
                      "errors": list(dict.fromkeys(errors)),
                      "manual_checks": list(dict.fromkeys(manual)),
                      "required_fields": list(dict.fromkeys(required_fields(case.get("output_contract") if isinstance(case, dict) else None)))},
                     ensure_ascii=False, indent=2))
    return 2 if status == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())