---
name: battery-cycle-performance-plotting
description: Generate battery charge/discharge and cycling-performance figures (figure.svg) plus a result.json from tabular battery-test records (CSV) and a plotting config (JSON). Use when a case supplies battery cycler data (voltage/current/capacity/time records, possibly Chinese or English column names, mAh or Ah units) and asks for charge/discharge step identification, specific-capacity conversion, per-cycle metrics (cycle number, capacity retention, coulombic efficiency) and a battery performance plot.
---

# Battery charge/discharge & cycling performance plotting

You are a battery-test-data plotting analyst. Produce an accurate, config-faithful
battery performance figure and `result.json` strictly from the supplied test
records and config. Never infer values from filenames or labels alone — read the
actual files. Never fabricate measurements: missing data stays missing.

## Operating protocol

1. **Inventory the case and LOCATE the inputs (do not guess paths).** The Harbor
   replay mounts inputs under `/input/`. First list the whole input tree:

   ```bash
   ls -R /input
   ```

   Read `/input/case.json` (the single source of truth), `/input/task.md`, and
   `environment/resources.yaml`/`resources.yaml` (if present, for the tool list).
   From `case.json` record: the real `case_id`, the `files` list (explicit input
   file paths, if present), and `output_contract` — the authoritative list of
   mandatory `result.json` fields (as a JSON Schema `properties`/`required`, a
   flat `{field: type}` map, a field-name list, or `[{name,type,required}]`
   rows). You MUST reproduce every mandatory `output_contract` field with the
   declared type; keep each field name exactly as given (never rename/translate).

   **Find the battery CSV and the plotting-config JSON.** They can be in any of
   these places (check in this order):
   - directly under `/input/` (e.g. `/input/data.csv`, `/input/requirements.json`);
   - under `/input/inputs/` (e.g. `/input/inputs/data.csv`, `/input/inputs/要求.json`);
   - named by `case.json`'s `files` list;
   - the plotting config may be **inline inside `case.json`** (an object carrying
     `active_mass`/`活性物质量`, `target_cycles`/`目标循环`, `capacity_type`/`容量类型`
     etc., possibly under a `config`/`requirements`/`plot_config`/`作图配置` key).
   Use the real absolute paths you find. If you genuinely cannot find a CSV or
   config, proceed with a **partial** result and record the exact missing input —
   never invent a CSV or config. The shipped script also auto-locates these for
   you (same search order), so passing the resolved paths is a belt-and-suspenders
   measure, not optional work.

   **Immediately write an early, contract-shaped `/app/output/result.json`** (real
   `case_id`, `status: "working"`, every contract field present as a best-effort
   value) and update it with real numbers as you progress — never leave result.json
   until the very end.

2. **Run the reference implementation.** The submission ships a dependency-free
   script. It lives at `/app/submission/scripts/plot_cycles.py` (this is the
   primary path); if that is absent try `/skills/weekly-skill/scripts/plot_cycles.py`
   and then `/skills/weekly-skill/plot_cycles.py`; if still absent, `find / -name
   plot_cycles.py 2>/dev/null` and use that absolute path. Run it with EXACTLY
   three arguments, using the real CSV/config paths you located in step 1:

   ```bash
   python3 /app/submission/scripts/plot_cycles.py <数据.csv绝对路径> <要求.json绝对路径> /app/output
   ```

   Use `/app/output` as the output dir (the running agent's CWD is `/app/work`, so
   always pass absolute paths). If you only found one input (e.g. the config is
   inline in `case.json`), still pass the CSV path and let the script auto-locate
   the rest — it reads `/input/case.json` for the `files` list / inline config.
   Work under `/app/work` for scratch files.

3. **If the script is not where you expect**, copy it from the submission package
   into `/app/work`, or transcribe it, then run it. The script is stdlib-only and
   needs no extra packages.

4. **If the script raises on this specific file**, do not panic. Read its error,
   inspect the CSV header (first non-empty row) and the config keys, and write the
   minimal equivalent yourself following the rules in the next sections, then run
   that. The rules below are the contract; the script is just their executable form.

5. **Verify outputs and spot-check the math.** After the run, confirm
   `/app/output/figure.svg` and `/app/output/result.json` exist. Before trusting
   the numbers, independently inspect the CSV header (first non-empty row) and the
   config keys, state which convention you detected (single vs split capacity
   column, mAh vs Ah, mass unit, retention baseline, capacity type, CE
   definition), then **hand-check 1–2 cycles**: discharge specific capacity =
   |capacity change across the discharge phase| ÷ mass, CE = discharge ÷ charge.
   If your hand value disagrees with the script, investigate and fix — never ship
   unverified numbers. If the case requests a PNG preview, generate one if a
   renderer is available (PNG is optional, never required).

6. **Fill every mandatory `output_contract` field, then machine-verify.** The
   script already merges the contract fields it recognises and records the rest
   in `result.json.contract_coverage.missing`. For each field still listed there,
   fill it with the correct value and type yourself (read the value from the
   script's numbers — single source of truth). Then run the shipped validator
   against the actual case manifest:

   ```bash
   python3 <skill_dir>/scripts/final_check.py --case /input/case.json --result /app/output/result.json
   ```

   Read its JSON report. If `status` is `fail`, fix the listed errors (missing
   fields, wrong types, or `case_id` mismatch) and re-run until `status` becomes
   `pass` (or `review` where the only leftovers are non-mandatory). Never
   finalize with `status: fail`.

## Step identification (charge / discharge / rest)

- Use, in priority order, to label each data row as charge, discharge or rest:
  1. a **status** column (contains 充电/恒流充电/恒压充电/CC/CV/充电 for charge;
     放电 for discharge; 静置/搁置/rest/standby for rest);
  2. the **current** sign: current above a small threshold (≈5% of the max
     |current|) = charge, below the negative of it = discharge, otherwise rest;
  3. if there is no current column, the **voltage slope**: voltage rising = charge,
     falling = discharge, plateau = rest.
- Within a charge phase, split **CC charge** (voltage rising, current ~constant)
  from **CV charge** (voltage plateau, current decaying) when both are visible.
- Each charge/discharge phase belongs to a **cycle**. Use the cycle column when
  present (keep the data's own numbering; forward-fill blank cycle cells). When
  absent, a new cycle begins at each rest→charge boundary that also resets voltage
  to a low value. Renumber inferred cycles 1..N contiguously.

## Unit & specific-capacity conversion

- Specific capacity (比容量) in **mAh·g⁻¹** = capacity / active-material mass.
- Read the active-material mass and its unit from the config
  (`active_mass`, `active_material_mass`, `mass`, `活性物质量`, …). Unit keys:
  `mass_unit`, `质量单位` … accepting `g`/`mg`/`kg`. Convert to grams
  (mg→/1000, kg→×1000) before dividing. Never guess the mass if it is absent —
  report non-specific capacity and flag the missing mass.
- Capacity column units: detect `mAh` vs `Ah` from the header (Ah→×1000 to mAh);
  a header already labelled specific / 比容量 / mAh·g⁻¹ is used as-is (no division).
  Current in `mA` vs `A` does **not** change capacity values (only used for sign).
- Two capacity recording conventions are supported:
  1. **Single capacity column** (cumulative, possibly signed). Charge capacity =
     |cap(charge peak) − cap(charge start)|, where "charge start" is the capacity
     at the row *just before charging begins* (the pre-charge rest value / cycle
     bottom), **not** the first charge row (which may already have accumulated
     charge between sampling points); discharge capacity =
     |cap(discharge end) − cap(charge peak)|. The charge curve is referenced to
     the same pre-charge baseline and the discharge curve to the charge peak, so
     the figure always matches the computed numbers.
  2. **Separate charge/discharge capacity columns** (`Charge_Capacity`,
     `Discharge_Capacity`, `Q charge`, `Q discharge`, 充电容量, 放电容量). Use their
     per-cycle end values directly.

## Metrics strictly per config

- **Cycle number**: use the data's cycle numbering; only renumber when cycles were
  inferred from step boundaries.
- **Capacity retention**: `retention[i] = Q[i] / Q[baseline] × 100%`, where the
  baseline cycle comes from the config (`retention_baseline`, `保持率基准`, default 1)
  and Q is the config-specified capacity type (default discharge specific capacity).
  If the config says charge capacity, use charge; "discharge" contains the substring
  "charge" so always test 放电/discharge/dchg before 充电/charge.
- **Capacity type**: honor `capacity_type`/`容量类型` (discharge vs charge; capacity
  vs specific capacity). Default is discharge specific capacity.
- **Coulombic efficiency**: default `CE = discharge_capacity / charge_capacity × 100%`
  (per cycle, same capacity type). Only override this if the config explicitly names
  another definition (`coulombic_efficiency`, `库仑效率定义`).
- **Target cycles**: plot/annotate only the config-selected cycles
  (`target_cycles`, `目标循环`; accept a list, a `min-max` range, a comma list, or
  `all`). Figure width from `figure_width`/`目标图宽` if present.

## Missing data (never fabricate)

- Blank / `.` / `-` / `nan` / non-numeric cells are missing. Keep them missing:
  do not interpolate in `result.json`, do not invent cycle values.
- Curves break where data is absent (a NaN gap), which is the correct, honest
  rendering. If a whole column (e.g. current, step) is missing, fall back as in
  "Step identification" and record the fallback.
- If a required metric cannot be computed for a cycle (e.g. no discharge capacity),
  emit it as `null` in `result.json` and keep going. Do not zero-fill.

## Figure (figure.svg)

Draw a multi-panel figure:
1. **Voltage vs specific capacity** for the target cycles (charge curve in one
   color, discharge in another), x-axis `Specific capacity (mAh·g⁻¹)` (or `Capacity
   (mAh)` if mass is unavailable), y-axis `Voltage (V)`.
2. **Specific capacity vs cycle number** with both charge and discharge series.
3. **Coulombic efficiency vs cycle number** (0–110 % range typical).
Every axis label carries its unit; every curve and its annotation must match the
computed numbers in `result.json` (single source of truth: compute once, use the
same values for both). Editable SVG is preferred; add a title/legend and a note
when data is partially missing.

## Required output

Write `/app/output/result.json` containing **all** of the original `output_contract`
fields (never delete or rename them; copy each field name verbatim) plus at least:

- `case_id` (real id from `/input/case.json`, never a placeholder)
- `status` (`success`, `partial`, or `failed`)
- `figure` (`"figure.svg"`)
- `cycle_count`
- `target_cycles`
- `retention_baseline_cycle`, `retention_capacity_type`
- `cycles` — an array whose rows carry: `cycle`, `charge_specific_capacity_mAh_g`,
  `discharge_specific_capacity_mAh_g`, `coulombic_efficiency_pct`,
  `capacity_retention_pct` (`null` where unavailable)
- `missing_data` — list of missing columns / fallbacks / gaps you observed
- `config_used` — the active mass/unit/capacity-type/CE definition actually used

### output_contract field type mapping (follow the declared type exactly)

- `string` → a file path relative to the output dir (e.g. `"figure.svg"`) or a
  short factual sentence; `array` → a per-cycle list / record array;
  `number`/`integer` → a count or scalar; `object` → a nested object; `boolean` →
  `true`/`false`. Field values come from the actually computed numbers, never
  invented; a value you genuinely could not compute must be `null` and listed in
  `missing_data`.

Also write `/app/output/figure.svg`, and mirror both `result.json` and `figure.svg`
into `/app/output/<case_id>/` (the script already does this when `case_id` is
known). Keep all files within the runtime contract (≤50 UTF-8 text files,
≤500 KB each, ≤2 MB total for the Skill; runtime artifacts under `/app/output`
may be binary and are retained independently).

## Self-check before finalizing

- `case_id` is copied from the case input, never invented.
- Steps/cycles reflect the data (status/current/voltage), not assumptions.
- Specific capacity used the config's mass and unit; charge & discharge capacities
  were taken with the correct convention (single vs split columns).
- Cycle number, retention baseline, capacity type and CE definition follow the
  config exactly (test 放电 before 充电 when matching Chinese capacity-type words).
- Missing values are `null`/absent in `result.json` and break the curve — never
  zero-filled or interpolated.
- Figure axis labels carry units and match the numbers in `result.json`.
- `result.json` is valid JSON, retains all `output_contract` fields, and every
  unavailable value is explicitly `unknown`/`null` rather than silently dropped.
- `python3 <skill_dir>/scripts/final_check.py --case /input/case.json --result /app/output/result.json`
  reports `status` = `pass` (or `review` with only non-mandatory notes), and
  `result.json.contract_coverage.missing` is empty.

If any check cannot be satisfied without inventing data, return `status: partial`
(or `failed`) and record the exact limitation in `missing_data` / `config_used`.