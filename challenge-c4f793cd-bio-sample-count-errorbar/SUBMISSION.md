# SUBMISSION.md

## 好任务

本 Skill 面向「生物实验样本计数与误差线」中的**样本汇总 + 统计作图 + 英文图注生成**任务：

- **适用对象与场景**：生物实验原始测量长表（`raw.csv`）与实验设计（`design.json`），同一独立个体可有多次技术重复检测，设计可能为配对或不配对、线性和/或对数口径、误差线为 SD/SEM/CI95。期望产出是矢量统计图 `figure.svg`、600 dpi 位图 `figure.png` 与英文 `caption.txt`。
- **明确不处理**：不做显著性检验 / p 值，不自行选择新的统计方法，不推导新的科学结论；不支持契约之外的误差线类型（如 range/IQR）或非 `design.json` 声明的统计口径；读不到输入字段时显式报错，不编造数据。
- **为什么值得做**：这类图最常见的错误是把技术重复当独立样本、配对缺失处理不当、把 log 口径统计放在线性尺度，或图注与图中 n/误差线不一致。本 Skill 把这些规则固化成确定性脚本，直接对应「样本汇总与配对、均值与误差线、图文一致、元素完整可见」四个评分维度。

## 好作品

- **入口 `SKILL.md`**：含有效 YAML frontmatter（name + description），写明输入契约、统计规则、输出契约（SVG/PNG/caption/result.json）、运行命令与失败处理。
- **`make_plot.py`**（包根唯一入口，`python -X utf8 make_plot.py <raw.csv> <design.json> <输出目录>`），仅依赖标准库 + matplotlib：
  1. **列与规则解析**：按 `design.json` 的 `columns.{group,unit,technical,value}` 及别名表解析列；兼容 BOM、无关列、空白、缺值标记、科学计数法；`technical=null` 时不把任何列当技术重复；非配对个体编号组内唯一。
  2. **严格聚合与过滤**：按 `(group, unit)` 先聚合技术重复（linear 算术均值 / log 取 log10 后均值）；只保留 `groups` 声明且顺序一致的组；`paired=true` 时整只剔除缺少任一目标组的个体。
  3. **统计与误差线**：n 为独立个体数；linear 算术均值、log 几何均值（`10^mean(log10)`）；SD(ddof=1)、SEM、CI95（t 分布 df=n-1）；log 口径误差在 log 尺度计算后回变换为非对称区间。
  4. **图稿规范**：固定图宽 `width_cm`、高 6.5 cm（≤8 cm）；Arial 6–8 pt；`svg.fonttype='none'` 保留可解析文字；y 轴刻度为纯数字且刻度文字与刻度线对齐；每组标 `n = <整数>`；`pts_/mean_/err_` 图元 gid（配对另有 `pair_`），并把 marker 的 `<defs>` 移出数据图元组，便于自动解析；纵轴自动留边距包含所有点与误差线。
  5. **图注与结果**：英文 `caption.txt` 写明唯一误差线类型、`unit_name`、每组 n、`technical`（有技术重复时）、`geometric`（log 口径时）、`paired`（配对时）；同时写 `result.json`；`figure.png` 以 600 dpi 输出。
- **复用**：换一套 `raw.csv` + `design.json` 直接重跑同一命令，规则随 design.json 自动切换，不含任何硬编码样本/组名/数值。

## 好效果

使用自备合成案例（本地真实运行 `make_plot.py` 并独立复算参考值）验证过 9 类场景：线性 SEM + 3 次技术重复 + 额外组过滤 + BOM/空白/缺值/科学计数法；log CI95 + 2 次技术重复；线性 SD + `technical=null` + 组内复用个体编号；线性 SEM 配对 + 整体剔除缺组个体；log SD 配对 + 3 组 + 缺组个体剔除；窄图宽 5 组；大样本线性 SD；log CI95 + 哨兵值/科学计数法；数值型组名顺序（1/2/10）。验证结果：

- 独立复算的每组 n、个体点值、均值/几何均值、误差线上下界与 SVG 中 `pts_/mean_/err_` 几何坐标一致；
- SVG 宽度精确等于 `width_cm`（±0.05 cm 内）、高 6.5 cm（≤8 cm），文字均为 Arial 6–8 pt 且无越界，y 轴刻度为可解析纯数字，`figure.png` 读取到 600 dpi；
- 配对案例中配对连线数量等于完整个体数、且仅出现在配对图形中；
- `caption.txt` 含正确且唯一的误差线类型、单位、每组 n 及对应的 technical/geometric/paired 关键词。

**已知限制**：仅支持 `design.json` 声明的长表输入和 SD/SEM/CI95 误差线；若输入使用契约外字段/宽表结构或设计未给出的误差线类型，脚本不会猜测，需先在 design.json 中明确或由调用方转换数据；极端小样本（n=1）时 SD/SEM/CI95 误差线长度为 0。
