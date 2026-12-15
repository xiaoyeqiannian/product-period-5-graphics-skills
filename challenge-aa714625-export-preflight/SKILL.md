---
name: scientific-export-preflight
version: 1.0.0
description: Deterministic export of a matplotlib scientific figure to TIFF/PDF/EPS exactly per a technical specification (file name, physical size, resolution, color mode, compression, font, transparency, line width, size limit), plus a genuine read-back preflight check (preflight.json) and a contract-complete result.json. Use when the task gives a requirements config and a Python plot script exposing make_figure(), and asks to export a figure file, verify it, and report measured-vs-required compliance.
---

# Scientific Export & Preflight

Use this skill whenever a task asks to **export a scientific figure from an existing matplotlib figure** to a target file (TIFF / PDF / EPS) **according to a technical specification**, then **verify the actual file** and report, per indicator, the `required` value, the `measured` value and whether it passes.

Everything is done by one deterministic script (`scripts/export_artwork.py`). Your job as the agent is to locate the two inputs, call the script exactly once per case, and then double-check that the outputs exist and `result.json` satisfies the case's `output_contract`.

## Operating contract (read first, every run)

1. Read the **actual files** under `/input/`: `case.json`, `task.md`, and every other file. Never assume their names or contents; `ls`/list first, then read.
2. `case.json` is the single source of truth for: the real `case_id`, the location or inline content of the **requirements config** (目标文件名 `file_name`、格式、物理尺寸、分辨率、颜色模式、压缩方式、字体、透明度、线宽、文件大小限制), the **plot script** (a `.py` defining `make_figure()`), and the **`output_contract`** (the exact `result.json` fields you must emit).
3. Work under `/app/work/<case_id>/`. Write final artifacts to `/app/output/` — that includes the exported figure file, `preflight.json`, and `result.json`.
4. Use the **real** `case_id` everywhere. Never write `runtime-assigned`, `EXAMPLE-*`, or a made-up id.

## The one command

The script ships inside the skill package. Locate it once, then call it with absolute paths:

```bash
# the script is at one of these (both point at the same file in the eval container):
#   /app/submission/scripts/export_artwork.py
#   /skills/weekly-skill/scripts/export_artwork.py
ls /app/submission/scripts/ 2>/dev/null || ls /skills/weekly-skill/scripts/ 2>/dev/null

python3 /app/submission/scripts/export_artwork.py <要求.json> <作图脚本.py> /app/output --case-json /input/case.json
```

- `<要求.json>` — the requirements config (a path you prepared; see below).
- `<作图脚本.py>` — the plot script that defines `make_figure()`.
- `<输出目录>` — use `/app/output` (or `/app/output/<case_id>/` if you mirror outputs there; keep it consistent). **Use the absolute path**, because the agent's working directory is `/app/work`, not the skill package directory.
- `--case-json /input/case.json` — lets the script read the real `case_id` and `output_contract` and emit a contract-complete `result.json`.

The script prints a one-line JSON summary to stdout. `all_pass=true` means every measured indicator passed. If neither `/app/submission/scripts/` nor `/skills/weekly-skill/scripts/` exists, `find / -name export_artwork.py 2>/dev/null` and use that absolute path.

## Step-by-step workflow

### 1. Read the input

- `ls -R /input` (or list the directory). Read `case.json` and `task.md` completely.
- From `case.json`, extract:
  - `case_id`
  - the **requirements config**: either inline (e.g. a `requirements` / `config` / `spec` / `export` object) or a reference to a `.json` file path under `/input/`.
  - the **plot script**: a `.py` file path or a field naming it.
  - `output_contract` (if present) — keep it for the final check.

### 2. Prepare the requirements file (if not already a file)

The script needs a standalone JSON file for `<要求.json>`. Therefore:

- If `case.json` points to an existing `*.json` file under `/input/` — use that path directly.
- If the requirements are inline in `case.json` — dump that object to `/app/work/<case_id>/requirements.json` with `json.dump(..., ensure_ascii=False)` and use that path.
- If `case.json` gives the requirements as free text or you cannot locate it, stop and return a partial, honest result — do not invent a requirements file.

The requirements object must provide at least `file_name` (e.g. `"fig1.tiff"`), `format` (`tiff`/`pdf`/`eps`), and the physical size (e.g. `"size": {"width": 8, "height": 6, "unit": "cm"}` or `"size": [3.5, 2.6]` with `"unit": "in"`). The script tolerates many key spellings and handles `in`/`cm`/`mm`/`px` units.

### 3. Locate the plot script

- Find the `.py` file under `/input/` that defines `make_figure()`. It may be named anything; check with `grep -l "def make_figure" /input/*.py` if unsure.
- Do not modify the plot script. It is the source of the artwork; only `export_artwork.py` may load and layout it.

### 4. Run export_artwork.py

```bash
python3 /app/submission/scripts/export_artwork.py <要求.json> <作图脚本.py> /app/output --case-json /input/case.json
```

(If the script is not under `/app/submission/scripts/`, use the absolute path you found in the step above, e.g. `/skills/weekly-skill/scripts/export_artwork.py`.)

The script will:
1. set the exact physical size and (if the spec does not fix a `font_size`) rescale fonts proportionally, run `tight_layout`, and iterate until no text/label is clipped at the figure edge;
2. export the file (`file_name` and format from the config) with the requested resolution, color mode, compression, transparency and TrueType font embedding;
3. **re-open the produced file** and measure each indicator from the file itself (pixel dims / dpi tag / compression tag for TIFF; MediaBox / font embedding / background-paint for PDF; BoundingBox / font for EPS) — never echo the requested value;
4. write `preflight.json` (each indicator has `required` / `measured` / `pass`, plus top-level `all_pass`) and `result.json`.

### 5. Verify the outputs

After the command, confirm in `/app/output/`:
1. `preflight.json` exists and parses; it has `all_pass`, and a `checks` list where every item has `required`, `measured`, `pass`.
2. `result.json` exists and parses; it contains the real `case_id` and **every** field named by `output_contract`, with the correct JSON type.
3. The exported figure file named by `file_name` exists and is non-empty.

If `result.json` is missing any `output_contract` field, add it yourself with the real value (read `/app/output/preflight.json` — `exported_file`, `format`, `all_pass`, `checks_passed`, `checks_total`, `file_size_bytes`, `dpi`, `color_mode` are all there). Do not change `case_id`.

### 6. Honesty rules for the report

- Every `measured` value must come from actually reading the produced file. The script already does this; if you add anything by hand, re-derive it from the file or from `preflight.json` — never guess.
- If a requirement is not applicable to the target format (e.g. raster `compression` for PDF/EPS, or `transparency` for EPS), report it as `n/a` with a one-line reason, and only then mark it pass.
- Never claim compatibility with software you did not actually run. The checker renders/reads the file; your job is only to state what the file itself shows.

## result.json contract

`result.json` must contain the real `case_id` and all fields named by the input `output_contract` (correct types). The script fills the common ones automatically; always merge in any missing `output_contract` key with its real value. Minimal shape:

```json
{
  "case_id": "<real id from input>",
  "status": "complete",
  "exported_file": "fig1.tiff",
  "format": "TIFF",
  "all_pass": true,
  "checks_passed": 10,
  "checks_total": 10,
  "file_size_bytes": 84320,
  "physical_size_in": {"width": 3.15, "height": 2.36},
  "dpi": 300,
  "color_mode": "RGB",
  "transparent": false,
  "font_embedded": null,
  "preflight": {"all_pass": true, "checks_passed": 10, "checks_total": 10, "readable": true, "file_size_bytes": 84320}
}
```

## Failure handling

- **Requirements missing / ambiguous**: return `status: partial` in `result.json`, list exactly what is missing, do not invent it.
- **Plot script has no `make_figure()`**: report the error honestly; do not patch the script to fake a figure.
- **Unsupported / unreadable target format**: return partial and say why.
- **Font not installed**: matplotlib falls back to its bundled font (DejaVu). The script still embeds the font (TrueType). Report `font_embedded: true` only when the file actually contains the font program.
- **A label still clips after layout**: the script records it in `preflight.json` (`edge_clipping`) and marks that indicator fail — it also tries to shrink fonts first, so this is rare. Do not hand-edit the exported file to hide it; report it.