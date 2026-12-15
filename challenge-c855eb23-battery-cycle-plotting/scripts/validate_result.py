#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
validate_result.py — dependency-free validator for battery-plot result.json.

Exit codes:
  0 = valid
  1 = JSON error list printed
  2 = file missing or unparseable

Usage:
  python3 validate_result.py /app/output/result.json
  python3 validate_result.py --contract-keys field_a,field_b /app/output/result.json
"""
import sys
import json


def validate(path, extra_keys=None):
    extra_keys = extra_keys or []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return ["file not found: %s" % path]
    except json.JSONDecodeError as e:
        return ["invalid JSON: %s" % e]

    if not isinstance(data, dict):
        return ["result.json must be a JSON object"]

    errors = []

    case_id = data.get("case_id")
    if not case_id or str(case_id).strip() in ("", "runtime-assigned", "placeholder", "null", "None"):
        errors.append("missing or placeholder case_id")

    if "status" not in data:
        errors.append("missing status")
    elif data["status"] not in ("success", "partial", "failed", "complete"):
        errors.append("invalid status: %r" % data["status"])

    if "figure" not in data:
        errors.append("missing figure field")

    cycles = data.get("cycles")
    if not isinstance(cycles, list) or not cycles:
        errors.append("cycles must be a non-empty array")
    else:
        req = ("cycle", "charge_specific_capacity_mAh_g",
               "discharge_specific_capacity_mAh_g",
               "coulombic_efficiency_pct", "capacity_retention_pct")
        for i, c in enumerate(cycles):
            if not isinstance(c, dict):
                errors.append("cycles[%d] is not an object" % i)
                continue
            for k in req:
                if k not in c:
                    errors.append("cycles[%d] missing %s" % (i, k))

    for k in extra_keys:
        if k not in data:
            errors.append("missing contract key: %s" % k)

    return errors


def main():
    args = sys.argv[1:]
    extra = []
    path = None
    i = 0
    while i < len(args):
        if args[i] == "--contract-keys" and i + 1 < len(args):
            extra = [x.strip() for x in args[i + 1].split(",") if x.strip()]
            i += 2
        else:
            path = args[i]
            i += 1

    if not path:
        print("usage: validate_result.py [--contract-keys a,b] result.json", file=sys.stderr)
        sys.exit(2)

    errors = validate(path, extra)
    if errors:
        print(json.dumps(errors, ensure_ascii=False, indent=2))
        sys.exit(1)
    print("OK")
    sys.exit(0)


if __name__ == "__main__":
    main()