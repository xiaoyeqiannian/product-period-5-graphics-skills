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
- `/input/inputs/series/*.svg` —— 系列图稿（2~3 张）
- `/input/inputs/series/style.json` —— 已确认样式规则（配色/字体/线型等）
- 可选：`/input/inputs/series/assets_map.json` + 素材 SVG（如 `sample_tube.svg` 等）
- 可选：`/input/inputs/series/terms.csv` —— 术语/名称对照

## 输出（写入 `/app/output`，全部用 UTF-8）
- `series_*.svg` —— 统一风格后的可编辑 SVG（与输入同名，逐张保留）
- `series_*.png` —— 每张图真实渲染的 PNG 预览（能渲染才写；不能则如实记录）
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
运行（stdlib 纯 Python，无第三方依赖）：

```bash
python3 /app/submission/scripts/unify.py \
  --case /input/case.json --task /input/task.md \
  --series /input/inputs/series --out /app/output --work /app/work
```

脚本做什么（全部确定性、可复现）：
1. 从 style.json 抽取调色板/字体/线型，写入 `style_config.json`。
2. 对**所有**图稿用**同一张全局配色表**改色（同一源颜色在所有图里映射到同一目标色、保持不同对象的颜色数量与区分度），并统一字体族、描边宽度/线型；其余（几何、文本、结构）原样保留——**文字/背景/墨线不会被改色**。
3. 若有 `terms.csv`：替换 `<text>` 内的名称，写出变更记录。
4. 尽力渲染每张图成 PNG 预览；渲染失败时在报告里如实标注。

脚本结果写到 `/app/work/`（过程文件）与 `/app/output/`（最终产物）。

### Step 3.5 · 素材复用（有 assets_map.json 时才做，独立评分维度）
脚本已把素材清单与 assets_map 写进 `asset_map.json`，但**真正把素材用进图稿由你完成**（素材与目标对象的语义对应只能由你判断）：
1. 读 `asset_map.json`（含 assets_map.json 原样 mapping 与素材文件清单）。
2. 弄清每条映射：哪个对象/角色 → 用哪个素材 SVG。素材 SVG 就在 `inputs/series/` 下。
3. 对每条映射：在目标图稿里找到对应对象（按 `id`/`aria-label`/文本标注/形状语义定位），把该对象的**画法**替换成素材 SVG 的图形内容——**保留目标对象的原位置与原尺寸**（用 `<g transform="translate(...) scale(...)">` 包裹素材的图形），删除目标对象旧画法、引用素材画法；定位不到时不硬塞，记入 `limitations`。
4. 替换后核对：对象数量不变、该对象出现在正确图稿的正确位置、素材画法来自真实素材文件、其余科学内容未动。
5. 完成后再解一次 `asset_map.json`：更新为「素材文件 → 图稿 → 对象/位置」的可复用对应表。

### Step 4 · 复核（不能跳过）
逐张打开（读取）输出的 SVG，核对：
- 对象数量、文本内容、箭头方向、版面朝向与输入**完全一致**（只变了样式）。
- 所有图稿配色/字体/线型**一致**。
- 素材确实按映射复用了；术语确实按 terms.csv 改对了。
发现脚本抽取的样式与你从 style.json 读到的不一致时：手动修正 `style_config.json`，再用 `--spec` 重跑一次：
```bash
python3 /app/submission/scripts/unify.py ... --spec /app/work/style_config.json
```
（`--spec` 会跳过自动抽取，完全按你给的样式配置执行。）

如果脚本对某些复杂 case 不适用或失败：**直接用脚本同款规则手工编辑 SVG**——只改样式属性，改完后仍要达到「统一 + 内容保留」两条铁律，并说明为何改用手工。

### Step 5 · 渲染 PNG 预览
若 Step 3 未产出 PNG：按运行环境 `environment/resources.yaml` 里的可用工具渲染（browser-automation / office-renderer / cairosvg / rsvg 谁有就用谁）。渲染不出的，在 result.json 与报告里如实标注「未渲染/原因」，不要删掉 SVG 交付。

### Step 6 · 写 result.json
在 `/app/output/result.json` 写：
- `case_id`：与输入一致。
- output_contract 的**全部**字段（值取自真实产物：真实文件路径、真实项数、真实状态）。
- 附加诚实字段：`status`（ok/partial）、`produced_files`（实际产出的文件清单）、`style_config`、`asset_map`、`changes`（改了什么：如「重着色 N 处、统一字体、替换素材 M 处、术语替换 K 处」）、`limitations`（未能完成/未验证的项）、`sources`（规则来自哪些输入文件）。
- **不编造**「已验证兼容性」「已运行的软件」「原始数据」等不存在的事实。

### Step 7 · 收尾自检
- result.json 可被 `json.load` 正常解析，`case_id` 非占位符，output_contract 字段无缺失。
- 所有输出文件都在 `/app/output` 下，可编辑 SVG 齐全。
- 若部分完成，明确写出「哪部分完成、哪部分缺失、为何」。

## 换一张 / 新增图稿时（复用路径）
拿到新图稿后，直接用已写好的 `style_config.json` + `asset_map.json`，对新手稿重跑
`python3 /app/submission/scripts/unify.py --series <新图稿目录> --spec /app/work/style_config.json ...`，
即可沿用同一套已确认的素材与样式规则，无需重新判断。

## 失败与异常处理
- 输入缺失（style.json / 某张 SVG 不存在）：如实记录缺失项，继续处理能处理的部分，result.json 标记 partial。
- 脚本报错：读报错 → 若因文件格式特殊，改用手工编辑并记录原因；不要反复原样重试。
- 渲染工具缺失：标注未渲染，SVG 照常交付。
- 无法判断的样式语义：保留原值、不猜，写明「该规则来源不明、保持原样」。