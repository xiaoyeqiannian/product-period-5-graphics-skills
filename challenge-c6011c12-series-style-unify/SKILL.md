---
name: series-figure-style-unify
description: 统一一组科研 SVG 系列图的视觉风格（对象画法、图标、配色、字体、线型），复用已确认素材与样式规则，且精确保留原始科学内容；新增/替换图稿时沿用同一套素材映射与样式配置。When the task provides multiple related SVG figures plus a style.json (and optionally assets_map.json + asset SVGs or terms.csv) and asks to unify their visual style / reuse confirmed assets, use this skill.
---

# 系列图素材复用与风格统一

把一组科研 SVG 图稿处理成「视觉统一、素材复用、内容精确保留」的系列图，并交付**可复用的样式配置与素材映射**，以及合法 `result.json`。

## 铁律（每条都要遵守，优先级最高）
1. **内容保护优先**：只改「样式属性」——`fill / stroke / stroke-width / stroke-dasharray / font-family / font-size / color / stop-color`。**绝不**改动几何（`path d`、`rect/ellipse/circle/line/polygon` 的坐标与尺寸、`transform`、`viewBox`）、`<text>` 的文本内容、节点数量、分组结构、箭头方向与任何科学标注的语义。所有系列图必须保持对象数量与版面朝向。
2. **先读再改**：一切判断基于实际上读到的文件内容，不得根据文件名或标签脑补科学内容。
3. **统一优先**：最终所有图稿使用同一套配色、字体、线型、图标规则——不是「每张图各改各的」。
4. **可复用**：样式规则与素材映射必须落成 JSON 文件，供新增/替换图稿时直接沿用。
5. **只写真实验证**：不得虚构「已运行某软件」「已通过某检查」「已渲染」等未发生的事；办不到就如实写明限制。

## 输入（固定路径，先全部读完）
- `/input/case.json` —— `case_id`、`files`、`output_contract`（**结果字段契约**，务必逐字段读全）
- `/input/task.md` —— 任务说明（可能有额外要求）
- `/input/inputs/series/*.svg` —— 系列图稿（按任务清单核对数量）
- `/input/inputs/series/style.json` —— 已确认样式规则（配色/字体/线型等）
- 可选：`/input/inputs/series/assets_map.json` + 素材 SVG（如 `sample_tube.svg` 等）
- 可选：`/input/inputs/series/terms.csv` —— 术语/名称对照

## 输出（写入 `/app/output`，全部用 UTF-8）
- `<图稿原名去扩展名>.svg` —— 统一风格后的可编辑 SVG（与输入同名，逐张保留）
- `<图稿原名去扩展名>.png` —— 每张图真实渲染的 PNG 预览（能渲染才写；不能则如实记录）
- `style_config.json` —— **可复用**的归一化样式配置（palette、字体、线型、规则来源）
- `asset_map.json` —— **可复用**的「素材 → 图稿/对象/位置」映射（有素材时必写）
- `result.json` —— 含 `case_id` + output_contract 声明的**全部**字段 + 诚实状态/来源/限制

## 步骤

### Step 0 · 读契约
读 `/input/case.json`，记下 `case_id`、`files` 与 `output_contract` 的每一个字段（字段名、期望类型、期望取值/路径）。读 `/input/task.md` 补充要求。**result.json 最终必须覆盖 output_contract 的所有字段**，不得漏、不得改名。

### Step 1 · 读样式
读 `style.json`，弄清它的实际结构（每个 key 的语义：哪是配色、字体、线型、图标规则）。把样式规则归一化成下面的 `style_config.json` 形状（值取自 style.json 原值，**不得编造**）；若 style.json 某项缺失就省略该项并记录。

```json
{
  "palette": ["#RRGGBB", "..."],
  "font_family": "…",
  "font_sizes": {"title": 12, "label": 9},
  "stroke_width": 1.5,
  "stroke_dasharray": "4,2",
  "background": "#FFFFFF",
  "color_map": {"#old": "#new"},
  "object_styles": {"组名或对象名": {"fill": "#…", "stroke": "#…", "stroke_width": 1.2}},
  "source": "从 style.json 提取；未提供者留空"
}
```

### Step 2 · 读素材与术语（若存在）
- 有 `assets_map.json`：读它，弄清「哪个对象/角色 ↔ 哪个素材 SVG」。核对素材 SVG 确实存在于 inputs 目录。
- 有 `terms.csv`：读它，弄清「原文 ↔ 应写名称」的对照（第 1 列原文、第 2 列替换词）。

### Step 3 · 统一每张图（用脚本，最稳）
先对照任务、文件内容和映射，列出本批全部图稿。把图稿和可用素材放在同一目录，排除无关 SVG。每次运行都用 `--figures` 列出图稿文件名，其余 SVG 只作素材候选。下例两个文件名需替换为实际清单。省略该参数时脚本优先选择 series_ 前缀，找不到时选全部 SVG，混合命名可能漏图或多交素材。

```bash
python3 /app/submission/scripts/unify.py \
  --case /input/case.json --task /input/task.md \
  --series /input/inputs/series --out /app/output --work /app/work \
  --figures series_a.svg panel_B.svg
```

脚本做什么（全部确定性、可复现）：
1. 从 style.json 抽取调色板/字体/线型，写入 `style_config.json`；并自动发现「对象名→颜色」映射（若 style.json 明确给出）写入 `object_styles`。
2. 对**所有**图稿用**同一张全局配色表**改色（同一源颜色在所有图里映射到同一目标色、保持不同对象的颜色数量与区分度），并统一字体族、描边宽度/线型；其余（几何、文本、结构）原样保留——**文字/背景/墨线不会被改色**（近灰描边/深灰中性色也归墨色、不改）。
3. **跨图标注统一（对象 + 文本一起）**：把**同名 `<text>` 标注**在各图里不一致的对象样式归一到同一值，覆盖——形状 `fill`、形状 `stroke`（描边色）、形状 `stroke-width`/`stroke-dasharray`（线型，仅当 style.json 未给全局值时）、文本 `font-size`（字号）、文本 `font-family`/`fill`（字体/文本色）。颜色优先 object_styles → 确认调色板中已有的色 → 多数色；字号/字体/线型按多数值。**标注文字按剥掉 `<tspan>` 等内层标签后的字面文字关联**（matplotlib 导出的 `<text><tspan>…</tspan></text>` 也能正确关联）。直接修「同一对象在 A 图红、B 图紫」「描边在 A 图深灰、B 图中灰」「同一标注在图间字号 12 vs 16」「同一对象在图间虚线 4,2 vs 实线」这类跨图裂口。
新增图沿用上批 style_config.json 时，保留 linked_fills 和 linked_strokes。若 SVG 编号不同，使用一致的 data-id、标注与 data-series-role 关联对象。每图只出现一次且至少两图时，分别记录严格多数填色和描边色。回读后核对无描边对象和不同透明度的对象。

3b. **跨图身份键统一（无文本标注对象也覆盖）**：除同名 `<text>` 标注外，脚本还会按元素身份键（`id`/`aria-label`/`data-name`/`data-id`/`name`，退到 `class` 的 token）把同一对象在图间不一致的形状 `fill`/`stroke`/`stroke-width`/`stroke-dasharray` 归一到同一值。这能覆盖「对象只在图里标了 id/name、没有可见文本标注」的跨图裂口。颜色优先 object_styles → 确认调色板已有色 → 多数色；`stroke-width`/`stroke-dasharray` 在 style.json 未给全局值时按多数值统一。
3c. **内联样式与属性形式同等处理**：对象的 `fill`/`stroke`/`stroke-width` 无论写在 `fill="..."` 属性还是内联 `style="fill:...;stroke:..."`（Inkscape/Illustrator 导出常见）里，脚本都能读、都能统一到同一值；改写时保持作者写法（内联形式就改内联）。
4. 若有 `assets_map.json` + 素材 SVG：脚本会**确定性嵌入**素材（按 id/aria-label/data-name/class 或同名 `<text>` 标注定位目标对象，把其画法替换成素材 SVG 的图形、保留原位置原尺寸）；定位不到时如实记录 `unlocated` 并跳过，绝不硬塞。
5. 若有 `terms.csv`：替换 `<text>` 内的名称，写出变更记录。
6. 直接产出 `/app/output/result.json`（含真实 case_id + 尽量覆盖 output_contract 字段 + 诚实 status/sources/limitations）；同时 `/app/work/result.fields.json` 存全部过程字段。
7. 尽力渲染每张图成 PNG 预览；渲染失败时在报告里如实标注。

脚本结果写到 `/app/work/`（过程文件）与 `/app/output/`（最终产物）。

### Step 3.5 · 素材复用复核（有 assets_map.json 时才做，独立评分维度）
脚本已**自动**把素材嵌入图稿并写入 `asset_map.json`（含 embed_log）。你要做的是**复核与补救**（素材与目标对象的语义对应由脚本定位 + 你复核）：
1. 读 `asset_map.json` 的 `embed_log`：哪些素材被 `embedded`、哪些 `unlocated`/`skipped`。
2. 对每条 `unlocated` 的映射：在目标图稿里找到对应对象（按 `id`/`aria-label`/文本标注/形状语义定位），把该对象的**画法**替换成素材 SVG 的图形内容——**保留目标对象的原位置与原尺寸**（用 `<g transform="translate(...) scale(...)">` 包裹素材图形）；定位不到时不硬塞，记入 `limitations`。
3. 对已 `embedded` 的：核对对象数量不变、该对象出现在正确图稿的正确位置、素材画法来自真实素材文件、其余科学内容未动。
4. 完成后更新 `asset_map.json` 为「素材文件 → 图稿 → 对象/位置」的可复用对应表。

### Step 4 · 复核（不能跳过）
逐张打开（读取）输出的 SVG，核对：
- 对象数量、文本内容、箭头方向、版面朝向与输入**完全一致**（只变了样式）。
- 所有图稿配色/字体/线型**一致**。
- 素材确实按映射复用了；术语确实按 terms.csv 改对了。
发现脚本抽取的样式与你从 style.json 读到的不一致时：将 `/app/output/style_config.json` 复制到 `/app/work/style_config.json` 后修正，再用 `--spec` 重跑一次：
```bash
python3 /app/submission/scripts/unify.py ... --spec /app/work/style_config.json
```
（`--spec` 会跳过自动抽取，完全按你给的样式配置执行。）

如果脚本对某些复杂 case 不适用或失败：**直接用脚本同款规则手工编辑 SVG**——只改样式属性，改完后仍要达到「统一 + 内容保留」两条铁律，并说明为何改用手工。

### Step 5 · 渲染 PNG 预览
若任务文字要求逐图预览，在 Step 3 的命令加 `--require-png`。契约含 previews 或 png_files 时自动启用。常规工具失败后脚本会尝试本机 Chrome/Chromium，使用独立配置和画布导出自包含 SVG，需要 Pillow 校验。外部图片、字体和无固定尺寸图稿需另核对。
若 Step 3 未产出全部 PNG：按运行环境 `environment/resources.yaml` 里的可用工具渲染（browser-automation / office-renderer / cairosvg / rsvg 谁有就用谁）。渲染不出的，在 result.json 与报告里如实标注「未渲染/原因」，不要删掉 SVG 交付。

补渲染后逐图打开解码，核对尺寸、标注、素材和图稿一一对应。按实际文件同步 previews、png_files、produced_files 和报告，只清除已解决的错误；必需预览仍缺失时保留 partial。

### Step 6 · 补齐 result.json
先核对任务原文的字段类型。列表式契约默认 figures 仅列 SVG，style_config 和 asset_map 指向已生成的相对文件名。若题面要求内嵌对象，请读相应 JSON 后填入，逐一检查路径存在且能解析。新增图复用时保留 role_styles 和原图 data-series-role 的大小写，核验同 ID 异角色的对照色、实测线和预测线。对照原图逐一核查素材位置、朝向和引用，检查报告中 skipped 和 unlocated 并在交付前修正可确定的漏项。

脚本已在 `/app/output/result.json` 写了含真实 `case_id` 的基线（status/produced_files/svg_files/png_files/style_config/asset_map/changes/color_map/limitations/sources + output_contract 原文）。你要做的是**读它、补全、再写回**（不要删已有键、不要改 case_id）：
- output_contract 里脚本覆盖不到的字段，用真实产物补上：真实文件路径、真实项数、真实状态、真实数量。
- 需要保留/新增的字段用产物事实填，**不编造**「已验证兼容性」「已运行的软件」「原始数据」等不存在的事实。
- 所有值只取自实际跑出的文件与日志；办不到就写进 `limitations`。

### Step 7 · 收尾自检
- result.json 可被 `json.load` 正常解析，`case_id` 非占位符，output_contract 字段无缺失。
- 将输入图稿清单与实际输出 SVG 按文件名逐一比对，确认没有漏图或多交素材。所有输出文件都在 `/app/output` 下，可编辑 SVG 齐全。
- 若部分完成，明确写出「哪部分完成、哪部分缺失、为何」。

## 换一张 / 新增图稿时（复用路径）
把上轮输出的 style_config.json 复制到 /app/work/，将 asset_map.json 和它引用的原始素材 SVG 放进新图稿目录。检查同目录是否有优先级更高的 assets_map.json，确认它仍适用。沿用 Step 3 的 case、task、out、work 参数，使用新的空输出目录，更新图稿清单并指定配置。
`python3 /app/submission/scripts/unify.py --series <新图稿目录> --figures panel_C.svg --spec /app/work/style_config.json ...`，
逐项对照上轮配置、素材嵌入日志和新图预览，确认角色及数量。

## 失败与异常处理
- 输入缺失（style.json / 某张 SVG 不存在）：如实记录缺失项，继续处理能处理的部分，result.json 标记 partial。
- 脚本报错：读报错 → 若因文件格式特殊，改用手工编辑并记录原因；不要反复原样重试。
- 渲染工具缺失：标注未渲染，SVG 照常交付。
- 无法判断的样式语义：保留原值、不猜，写明「该规则来源不明、保持原样」。