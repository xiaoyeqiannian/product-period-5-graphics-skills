---
name: figure-local-edit-versioned
version: 1.0.0
description: Local, surgical edits to scientific figures with strict protected-scope preservation and continuous multi-round version tracking. Use when a task asks to change the color, material, or shape of a specific object/region in a figure (SVG or raster) without altering anything else, and/or to chain several rounds of edits onto a specified base version without losing previously confirmed changes.
---

# Figure Local Edit with Version Protection

Use this skill whenever the task asks to **modify only a specified object or region of a scientific figure** (change its color / material / shape, or swap in a replacement asset), while **keeping everything else unchanged**, across one or more **consecutive rounds that each build on a specified base version**.

## Operating contract (read first, every run)

1. Read the **actual files** under `/input/`: `case.json`, the supplied task text, and every figure / spec / replacement-asset file. Never infer figure content or object identity from filenames or labels alone — open and inspect each file.
2. Treat `case.json` as the single source of truth for: the real `case_id`, the **base version** to use this round, the **target object/region**, the **modification instruction** (color/material/shape/replace), the **protection scope** (what must not change), and the **`output_contract`** (the exact result.json fields you must emit).
3. Work under `/app/work/<case_id>/`; write final artifacts to `/app/output/<case_id>/`. Use the real `case_id` from the input — never `runtime-assigned`, `EXAMPLE-*`, or a made-up id.
4. Preserve an append-only `run_log.jsonl` (one JSON object per line) recording: timestamp, action, input file, version chain, what was edited, tool exit code, and any error text.
5. Never fabricate experimental details or restore content that is not in the original figure. If you cannot find the target or a required input is missing, stop that round and return a partial, honest result — do not invent the change.

## Core principle: surgical edit, never regeneration

The task is scored on **whether ONLY the specified part changed**. The single most common failure is regenerating or re-rendering the whole figure, which silently changes the background, axes, fonts, and other objects. Therefore:

- For **SVG** input (the expected format): edit the document **as structured text/data**, changing only the substring(s) that belong to the target object. Never round-trip the whole document through a re-serializer unless you can prove no unrelated bytes changed.
- For **raster** input (PNG/JPG, only if provided): copy the base image and modify only the masked target region; copy every non-mask pixel **bit-for-bit** from the base.

If the target object is described only in natural language, resolve it to a concrete SVG element first (see "Locate the target" below) and then edit that element.

## Step-by-step workflow

### 1. Read everything and rebuild the version chain

- List `/input/` recursively. Read `case.json`, the task text, every figure (`*.svg` first; then raster), and any replacement-asset files.
- Record into `/app/work/<case_id>/versions/registry.json` a version chain. Each entry has: `version_id`, `base_version` (or `null` for the original), `round_index`, `source_file`, `targets`, `summary`.
- **Choose the base strictly as the input says.** If the input gives a base version id, load exactly that version file (from your own `/app/work/<case_id>/versions/` store or the input's version directory). If it gives a base figure file, copy that file. Do not silently substitute "the latest" when an explicit base is named.

### 2. Determine target(s) and protection scope

- From `case.json`, extract the exact target (object id / region / description) and the protection scope.
- For each figure, produce a short `plan.json`: `case_id`, `base_version`, `target`, `modification` (kind + params), `protect` (explicit list of every id/region that must remain byte-identical), `output_contract` (copied verbatim from input).

### 3. Locate the target (SVG)

Use the bundled helper `scripts/svg_local_edit.py`. It edits SVG as text while preserving every untouched byte:

```bash
python3 scripts/svg_local_edit.py locate FIGURE.svg --id TARGET_ID
```

- Resolve the target id first from `case.json`; if only a description is given, inspect the SVG (and any `data-label` / `inkscape:label` / `id` / `class` attributes) to find the matching object, and record the reason for that choice in `run_log.jsonl`.
- If more than one element matches (e.g. a legend swatch + a data marker), clone the decision: use the one the instruction names, and list the ambiguity in the change log.

### 4. Apply the modification (SVG)

- **Color change**: `python3 scripts/svg_local_edit.py edit F.svg --id TARGET --set fill=#RRGGBB` (also `stroke`, `stroke-width`, `opacity` when needed). Always set the value the input specifies.
- **Material / surface**: edit the target's fill pattern, gradient reference, opacity, or `filter` attribute. If the material is a `<linearGradient>`/`<radialGradient>`/pattern owned by the target, edit that definition's stops too (only the ones named by the target's `fill="url(#...)"`).
- **Shape change**: either edit the target's geometry attributes (`d`, `points`, `cx/cy/r`, `width/height`, `transform`) to the specified values, or use subtree replacement (next line) when an exact new shape is supplied.
- **Material / asset replacement**: `python3 scripts/svg_local_edit.py replace F.svg --id TARGET --with ASSET.svg --src-id SRC_ID` — this swaps the target object's whole subtree with the supplied asset subtree, leaving the rest of the file untouched.

After any edit, **verify preservation**:

```bash
python3 scripts/svg_local_edit.py verify F_edited.svg F_base.svg \
  --target TARGET --protect p1 --protect p2 ...
```

The tool reports `protected_ok/protected_bad/target_changed`. If `protected_bad > 0`, roll back and redo the edit so that only the target changed. If a subtree `replace` is used, `TARGET`'s original id disappears — verify the new id exists and that all `--protect` ids are still identical.

### 5. Cross-check the actual rendered result

- Render a preview if a renderer is available (`python3 scripts/svg_local_edit.py render F.svg -o preview.png`; it skips honestly when `cairosvg` is absent).
- Confirm the diff between `F_base.svg` and `F_edited.svg` shows **only** the target's substring changed. If the whole file re-indented or unrelated lines changed, that is a preservation failure and must be corrected.

### 6. Chain consecutive rounds (version protection)

- One round = one modification applied to one base version → one new version file.
- Name each output version deterministically, e.g. `/app/work/<case_id>/versions/v01.svg`, `v02.svg`, ... and mirror the current one to `/app/output/<case_id>/`.
- Every round MUST start from the input-specified base (often the *previous round's* confirmed output), and MUST carry forward all earlier confirmed edits. To guarantee this, **always copy the base version file and apply only this round's edit to that copy** — do not re-edit the original and do not re-apply earlier rounds by hand.
- After each round, append to `versions/registry.json` and to a human-readable `change_log.md` (one row per round: `version`, `base_version`, `target`, `change`, `protect_verified: yes/no`, `diff_summary`).

### 7. Raster fallback (only when no SVG is provided)

- Build a mask covering ONLY the target region (from the input's region coordinates or a supplied mask).
- Composite: `result = base`; then write the edited target pixels into `result[mask]` only, keeping `result[~mask] == base[~mask]` bit-identical.
- Verify at the pixel level: `assert (result[np.invert(mask)] == base[np.invert(mask)]).all()`, and report the mask coverage and the number of changed pixels in `change_log.md`.
- Use PIL/numpy; no external image-service call is required. If no usable mask/coordinates are given, do not guess — return partial and say why.

### 8. Produce the deliverables

Place under `/app/output/<case_id>/`:

1. `result.json` — **the final modified figure(s)** reference plus every field named by the input `output_contract`, filled with real values, plus `case_id`, `status` (`complete`|`partial`), and a `change_log` array. Field types must match the `output_contract` type hints (string vs array vs object/number).
2. The modified figure file(s) themselves (e.g. `figure_edited.svg`, and `figure_preview.png` when a renderer produced one).
3. A **before/after comparison**: either a side-by-side (`before_after.md`/`before_after.html`) or a `diff` summary plus a copy of the base and edited versions. Clearly mark which is before and which is after.
4. The modification records: `change_log.md` (and the machine-readable `versions/registry.json`).

Then write the merged `result.json` also at `/app/output/result.json` (the platform looks there for `case_id` + `output_contract` fields). Keep all paths inside `result.json` relative to `/app/output/<case_id>/`.

### 9. Final self-check before finishing

- `result.json` parses; contains the real `case_id`; contains **every** `output_contract` key; no `runtime-assigned` placeholder ids.
- The `--protect` verification passed for the final version.
- `change_log.md` lists every round with its base version and its verified protection result.
- The diff between the final version and the correct base shows only the intended target changes.

## Failure handling

- **Target not found**: record the search (ids/labels tried) and the raw evidence; if a closely matching candidate exists, report it as `ambiguous` and proceed only if the instruction unambiguously names it — otherwise return `status: partial` with the reason.
- **Malformed SVG**: try to repair only the target region; if unparseable, state the parse error and return partial. Never output a broken figure as `complete`.
- **Renderer missing**: PNG preview is optional; skip honestly and note it. Do not fabricate a preview file.
- **Ambiguous or conflicting instructions**: prefer the explicit base version and explicit target from `case.json`; record the conflict in `change_log.md`.
- **Missing input file**: return `status: partial`, list the missing path, and describe exactly what is needed, instead of guessing.

## result.json shape (minimal example)

```json
{
  "case_id": "<real id from input>",
  "status": "complete",
  "output_contract": { "<field>": "<value>", "...": "..." },
  "before": "before/…",
  "after": "figure_edited.svg",
  "comparison": "before_after.md",
  "change_log": [{ "round": 1, "base_version": "v00", "target": "markerA", "change": "fill #d62728 -> #ff7f0e", "protected_ok": true }]
}
```

`output_contract` above is only an illustration — always emit the fields the input's `output_contract` actually names, with the correct types, and keep `case_id` truthful.