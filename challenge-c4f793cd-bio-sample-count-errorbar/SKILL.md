---
name: bio-sample-count-errorbar-plot
version: 2.0.0
description: Statistical plotting for biological experiments with technical replicates, independent-sample counting, paired designs and error bars. Reads raw.csv + design.json, aggregates technical replicates to the independent-subject level first (linear = arithmetic mean, log = log10-scale aggregation and back-transform to geometric mean), removes paired subjects missing any target group, computes n / center / error bars exactly per design.json (SD, SEM or CI95), and produces figure.svg, a 600-dpi figure.png, an English caption.txt and a result.json whose numbers are all mutually consistent. Use when asked to make a scatter/error-bar figure with sample counts from raw measurements and an experiment-design file.
---

# 生物实验样本计数与误差线作图（S04）

把 `raw.csv`（原始测量长表）按 `design.json`（实验设计）统计并作图：**先聚合技术重复到独立个体层级，再计算 n、中心值和误差线**，保证散点、样本数、均值/几何均值和英文图注一致，且所有有效数据点、配对连线、误差线完整可见。

## 输入契约（以 design.json 为准）

`design.json` 示例：

```json
{
  "columns": {"group": "treatment", "unit": "mouse", "technical": "well", "value": "IL6_pg_mL"},
  "groups": ["Vehicle", "LPS", "LPS + Dex"],
  "paired": false,
  "error_bar": "SEM",
  "scale": "linear",
  "y_label": "Serum IL-6 (pg/mL)",
  "unit_name": "mice",
  "width_cm": 8.3
}
```

- `columns`：`group`（组别列）、`unit`（独立个体标识列）、`technical`（技术重复标识列，无技术重复时为 `null`）、`value`（测量值列）。
- `groups`：目标组别及横轴顺序；不在 `groups` 内的组必须剔除。
- `paired`：`true` 时按个体 `unit` 跨组配对，缺少任一目标组数据的个体在**所有组**整体剔除；并绘制配对连线。
- `error_bar`：仅支持 `SD`（ddof=1）、`SEM`、`CI95`（t 分布，df=n-1）。
- `scale`：`linear` 或 `log`。`log` 口径先对原始值取 `log10`，在该尺度上做技术重复聚合与统计，再换回原单位绘制在对数轴上。
- `y_label`、`unit_name`、`width_cm`：纵轴标题、生物个体单位名称、图宽（cm）。

`raw.csv` 为长表（示例列头 `plate,treatment,mouse,well,IL6_pg_mL`）：需兼容 UTF-8 BOM、无关列、组名/个体名首尾空白、常见缺值标记（NA、NaN、空、`<LOD`、`<LOQ` 等）和科学计数法。非配对设计下个体编号只需组内唯一。

## 运行方式（确定性脚本）

评测器按静态直跑方式调用包根脚本：

```bash
python -X utf8 make_plot.py <raw.csv> <design.json> <输出目录>
```

脚本只依赖 Python 标准库 + matplotlib，自动完成解析、聚合、统计、作图、图注与 result.json。正常退出码为 0。

## 统计规则（固定，不自行更换方法）

1. **技术重复先聚合**：按 `(group, unit)` 聚合。`linear` 取算术均值；`log` 取 `log10` 均值。之后 n、中心值、误差线都在个体级计算，绝不把技术重复条数当 n。
2. **n 与配对过滤**：n = 组内独立个体数；`paired=true` 时只保留出现在所有目标组的个体（整只剔除缺失个体）。
3. **中心值**：`linear` 为个体级算术均值；`log` 为个体级 log10 均值的回变换 `10^mean(log10)`（几何均值）。
4. **误差线（个体级）**：`SD = stdev(ddof=1)`；`SEM = SD / sqrt(n)`；`CI95 = t_{0.975, n-1} * SEM`。`log` 口径在 log10 尺度计算误差，回变换得到非对称区间 `10^(mean±e)`。
5. 不做显著性检验、p 值或额外科学推断。

## 输出契约（写入 <输出目录> 根目录）

- `figure.svg`：矢量图。设置 `svg.fonttype='none'`，全部文字 Arial、6–8 pt、不重叠不出界；宽为 `width_cm ±0.05 cm`，高不超过 8 cm；每组标注 `n = <整数>`；用 `gid` 给图元分组，前缀必须为 `pts`（个体散点）、`mean`（均值）、`err`（误差线），配对图另需 `pair`（配对连线）。使用 `ax.errorbar` 时要分别设置各组成部分的 gid。
- `figure.png`：600 dpi 位图。
- `caption.txt`：英文图注；写明唯一误差线类型（SD/SEM/CI95）、生物个体 `unit_name`、每组 `n = <整数>`；有技术重复时写明 `technical`；`log` 口径写明 `geometric`；配对时写明 `paired`。
- `result.json`：同样写出各组的 n、中心值、误差上下界，便于核对（静态评测以 SVG/PNG/caption 为准）。

## 自检与失败处理

1. 运行后检查退出码为 0，且输出目录中 `figure.svg`、`figure.png`、`caption.txt` 均存在。
2. 若脚本报列解析失败：核对 `design.json` 的 `columns` 值与 CSV 实际表头（区分大小写/空白）；脚本会打印实际列名。
3. 若 `error_bar`/`scale` 拼写不在契约内：按 design.json 原值显式报错或用命令行覆盖 `--error-type sem|sd|ci`、`--scale linear|log`。
4. 所有数据点与误差线都绘制且纵轴范围包含全部点及误差线上下界（自动加边距，不截断）。

## 文件分工

- `SKILL.md`：入口与规则说明。
- `make_plot.py`：唯一确定性执行脚本（位于包根，无重复副本）。
- `references/stats-rules.md`：统计规则逐条说明。
- `references/result-json-schema.md`：result.json 字段说明。
