---
name: fix-figure-text-and-bilingual-layout
description: "科研图稿文字修正与中英双语排版：按给定正确文字/中英对照表修正图片文字标签（错字、单位、科学符号），完成中文/英文/中英双语排版，保持非目标图形与逻辑关系不变。适用于文字纠错、长标签换行、字号字位调整与多语言版本排版。"
---

# 科研图稿文字修正与中英双语排版

在 Harbor 里先读 `/input/case.json`、`/input/task.md`、case 里引用的原图与 `environment/resources.yaml`（若存在）。**记住本案例的 `case_id` 与 `output_contract` 的每个输出字段（文件名、路径、类型）**，全程照它交付。工作目录 `/app/work`，最终实际产物与 `result.json` 写 `/app/output`。先落一份契约形状的早期 `result.json`，随证据更新，绝不等到最后才写、也绝不遗漏 `output_contract` 字段。

## 范围与边界（先读，防扣分）

- **只改指定的文字标签**。图稿的图形结构、曲线、数据点、坐标轴刻度、颜色、箭头与图例结构全部保持原样；能用矢量编辑就绝不重画整图。
- **替换文字、术语中英对照、目标语言版本都以输入给定为准**。不自行翻译专业术语；不为缩短文字而删科学限定语（如“反应”“归一化”“标况”）；即使任务提示词用中文提问，也不把要求保持英文（或双语）的图稿改成纯中文。
- 长标签要「换行 + 微调字号 + 微移位置」三件套，**不遮挡数据/关键图形，不与相邻标签重叠，不出画布**。

## 工作流

### 1. 读输入，建“编辑清单”

从 case.json / task.md 提取并归一化一个编辑清单（`/app/work/edits.json`），每项至少含：

```json
{"id":"label-1","source_text":"原文或原文线索","replace":{"zh":"中文替换","en":"English replacement"},"lang":"bilingual|zh|en","position":"标注对象说明或坐标/bbox","font":"字体要求或缺省","keep":true}
```

- 找不到某字段时，从 task.md 正文补充；字段名随 case 变化，**以实际文件为准，不要按你猜的键名硬编码**。
- 明确本 case 要求哪个语言版本；**只产出要求那一种，不额外生成未要求的语言版本**。

### 2. 定位原图并判格式

- 矢量（`.svg`，或带 `<text>` 的其它 XML 矢量）→ 走 **A 矢量精确替换**。
- 栅格（`.png/.jpg/.tif` 等）→ 走 **B 栅格局部重绘**。

### A. 矢量精确替换（优先，未改部分逐字节保持）

1. 解析 SVG/XML；按 `source_text` 全文匹配或按 `position` 对象说明定位目标 `<text>`（含其 `<tspan>`、`<textPath>` 子节点）。
2. 仅替换目标文本内容为规定的纠正串（注意保留 `x/y`、`text-anchor`、`dominant-baseline`、样式与 `transform`）。
3. 科学符号规范：上/下标用 `<tspan baseline-shift="super|sub">`（如 `×10<tspan baseline-shift="super">-3</tspan>`）；单位用 `µ`、`°C`、`mol·L⁻¹`、`mM` 等规范写法，与给定串**逐字符一致**，不自行“改进”。
4. 其它所有节点（路径、rect、circle、line、use、clipPath、defs、非目标 text）**一个字节都不动**。可用 `scripts/fix_svg_text.py --edits edits.json --src 原图 --out 输出` 帮助执行与自检。
5. 中文/双语需 CJK 字体：`font-family` 用兼容中日韩+拉丁的族（如 `"Noto Sans CJK SC", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif`），并设 `xml:lang="zh"`（双语可 `zh` + `en` 两段）。

### B. 栅格局部重绘（只动目标文字区域）

1. 用 case 给的定位/bbox（或先放大图按对象说明定位标签区）圈出最小替换框。
2. 用周边背景色/纹理对该框做局部涂盖（inpainting），**不得污染框外 1 像素**。
3. 用与周围一致/要求的字号、颜色、字体把纠正串画回，贴合原基线；中文用 CJK 字体。
4. 若环境提供图像编辑/生成工具或模型：只给“**改这一个标签、其余像素原样保留**”的单区域指令，禁整图重生成。

### 3. 排版规则（中/英/双语通用）

- **换行**：英文按词、中文按语义/词边界断行；单行约 6–12 字符（长标签先换行再缩字号）。
- **双语**：中英成对分组——推荐「中文
  English」同组竖排或「中文 (English)」同行；两者同字号同强调，不厚此薄彼；不要把中英拆到远离的两处。
- **字号**：先按原标签字号，超行才等比缩小，最小不小于能清晰辨认；多标签字号保持一致节奏（主标题≥轴标≥刻度）。
- **位置/间距**：替换后重算包围盒，检测与数据线/数据点/其它标签重叠；有重叠就沿可读方向小幅平移或换行，**优先让数据与图元，不遮关键图形**。
- **不越界**：文本框保持在图幅内，超界向内收。

### 4. 逐项核对（交付前必做，产出“标签核对结果”）

1. **文字准确**：读回产出图，逐标签确认渲染文字与给定串**逐字符一致**——拼写、大小写、上/下标、希腊字母、单位与科学符号都不差。
2. **语言版本**：确认产出的语言版本与 case 要求**严格一致**（zh / en / bilingual）。
3. **排版**：无文字重叠、无拥挤、无遮挡数据/关键图形、无越界；换行与字号合理。
4. **不变性**：对非目标区做前后对比（矢量化 diff / 逐像素 diff），确认图形结构、颜色、刻度、图例、箭头位置均未变。

### 5. 交付（照 `output_contract`）

1. 把修改后的图稿写到 `output_contract` 要求的**精确文件名与路径**（含要求的语言版本文件名，如 `figure_zh.svg`、`figure_bilingual.png`）。
2. 写标签核对结果（每标签：定位 → 原文 → 纠正串 → 语言 → 是否逐字符一致 → 排版/重叠结论）。
3. 写 `/app/output/result.json`：含真实 `case_id`（直接复制输入，禁止 `runtime-assigned`/`EXAMPLE-*` 占位）与 `status`（`complete|partial`），并**逐字段**覆盖 `output_contract`。

**`output_contract` 是一条 `{字段名: 类型}` 映射**，不是固定 schema（详见 `references/output-schema.md`）：

- 逐字段读键名与类型：`string→字符串（文件相对路径或核对结论文本）`、`array→数组（逐标签核对记录）`、`number→数字`、`object→对象`；**字段名原样保留**，不改名不翻译。
- 字段值取自真实产物，路径一律相对 `/app/output/<case_id>/`；不存在/未生成的路径不得写入。
- 先在 `/app/output/<case_id>/result.json` 落一份，同时把合并后的 result.json 也写到 `/app/output/result.json`（平台从那里读 `case_id` + `output_contract` 字段）。

### result.json 最小形状（示例；字段名以输入 `output_contract` 为准）

```json
{
  "case_id": "<真实 case_id>",
  "status": "complete",
  "figure": "figure_edited.svg",
  "language": "bilingual",
  "labels_check": [
    {"id": "label-1", "source_text": "Temprature (°c)", "corrected_text": "温度 (Temperature)\n°C",
     "language": "bilingual", "exact_match": true, "layout_ok": true}
  ],
  "unchanged_graphics_check": true
}
```

## 真实性

如实记录运行状态、产物与限制；没有做的检查不要写成“已通过”。若某标签的给定信息缺失导致无法唯一纠正，照实标注 pending 并写进 result.json，而不是猜一个填上。