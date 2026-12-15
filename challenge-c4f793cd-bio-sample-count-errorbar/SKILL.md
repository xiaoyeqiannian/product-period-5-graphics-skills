---
name: bio-sample-count-errorbar-plot
version: 1.0.0
description: Statistical plotting for biological experiments with technical replicates, independent-sample counting, paired designs and error bars. Reads raw.csv + design.json, aggregates technical replicates to the independent-subject level first (linear = arithmetic mean, log = log10-scale aggregation then back-transform to geometric mean), removes paired subjects missing any condition, computes n / center / error bars exactly per the design rules, and produces figure.svg, a 600-dpi figure.png, an English caption.txt and a result.json whose numbers are all mutually consistent. Use when a task asks to make a scatter/error-bar figure with sample counts from raw measurements and an experiment-design file.
---

# 生物实验样本计数与误差线作图（S04）

把 `raw.csv`（原始测量）按 `design.json`（实验设计）统计并作图，核心是**先聚合技术重复到独立个体层级，再算 n / 中心值 / 误差线**，保证图里的散点、样本数、均值/几何均值和英文图注完全一致、且所有数据点与误差线完整可见。

## 铁律（优先级最高）

1. **技术重复 ≠ 独立样本**：同一个体（subject）的多次技术重复先聚合为个体级观测值，之后 n、中心值、误差线**一律在个体级计算**，绝不允许把技术重复条数当 n。
2. **口径来自 design.json**：`scale`（linear/log）、误差线类型（SEM/SD/CI/range）、是否配对，全部以 design.json 声明为准，**不自行更换统计方法、不做显著性检验 / p 值**。
3. **对数口径**：先对原始测量取 `log10`，在 log 尺度上做技术重复聚合与全部统计，**再换回原单位显示**——组中心 = 几何均值 `10^mean(log10)`，误差线回变换后是**非对称**区间（×÷ 语义），图与 result.json 都用回变换后的原单位数值。
4. **配对设计**：把个体×组别的矩阵转置后，**任一**条件缺失数据的个体**整体剔除**；配对个体之间画连线。
5. **不猜、不编**：列名、规则读不到就打印出来的结果里如实报错，不得硬编码任何具体样本名/组名/数值。

## 输入（先定位再读）

- 在 `/input/` 下递归 `ls`，找到 `raw.csv` 与 `design.json`（二者可能直接在 `/input/` 或 `/input/inputs/` 下）。
- 读 `design.json`：它声明实验组别列、独立个体标识列、技术重复标识列、测量值列、是否配对、误差线类型、linear/log 口径（可能还有组顺序、坐标轴标签、标题、case_id）。
- 读 `raw.csv`：确认表头列名与 design.json 的对应关系。
- 若存在 `/input/case.json`：读出 `case_id` 与 `output_contract`（result.json 必须覆盖的字段）。
- 若存在 `/input/task.md`：读一遍，看是否有额外交付/字段要求。

## 输出（写入 `/app/output`，全部 UTF-8）

- `figure.svg` —— 矢量统计图稿。
- `figure.png` —— 600 dpi 位图统计图稿。
- `caption.txt` —— 英文图注（n、中心值类型、误差线类型、口径、配对关系与图一致）。
- `result.json` —— 含真实 `case_id` + output_contract 声明的全部字段 + 完整统计结果。

## 步骤

### Step 1 · 定位输入并运行脚本（确定性执行核心）

脚本 `make_plot.py` 已随本 Skill 打包（`/app/submission/make_plot.py`）。它读取 design.json 与 raw.csv，自动解析列名/规则（带别名表 + 数据驱动兜底），完成聚合、统计、作图、图注与 result.json：

```bash
python3 /app/submission/make_plot.py /input/raw.csv /input/design.json /app/output
```

若 raw.csv / design.json 不在 `/input/` 根目录，用实际路径替换。若存在 `/input/case.json`，脚本会在 design.json 同目录下自动找它并填入 `case_id` 与可识别的 output_contract 字段。

### Step 2 · 核对脚本输出去正确

脚本结束会在 stdout 打印**解析结果摘要**。逐项核对：

- `columns: value=… group=… subject=… replicate=… pair=…` 是否与你从 design.json 读到的列对应一致；
- `scale` / `error_type` / `paired` 是否与 design.json 声明一致；
- 每组 `n=` 是**独立个体数**（不是技术重复条数）；配对设计下 n=各条件共有的个体数。

**若某列被误解析**（design.json 用了陌生字段名），用显式覆盖重跑（脚本是确定性的，重跑安全）：

```bash
python3 /app/submission/make_plot.py /input/raw.csv /input/design.json /app/output \
  --value-col <测量值列> --group-col <组列> --subject-col <个体列> \
  --replicate-col <技术重复列> --paired --scale log --error-type sem \
  --case-id <真实case_id> --group-order A,B,C --xlabel <X轴> --ylabel <Y轴>
```

### Step 3 · 补全 result.json 的 output_contract

- 若 `/input/case.json` 声明了 `output_contract`，但脚本未能自动填全某些字段（值无法从统计结果推断），**读脚本已生成的 `/app/output/result.json` 里的 `n_per_group` / `mean_per_group` / `error_per_group` / `error_low_per_group` / `error_high_per_group`，把对应字段值补进 result.json**，字段名原样保留、类型与声明一致（string/array/number/object）。
- 保证 `case_id` 为真实值，禁止 `runtime-assigned`、`EXAMPLE-*` 之类占位符。

### Step 4 · 图注一致性自检（不能跳过）

读 `/app/output/caption.txt` 与 `/app/output/result.json`：

- caption 里的 `Sample sizes: n=…` 与 result.json `n_per_group` 一致；
- caption 里的 `Center values: …` 与 result.json `mean_per_group` 一致；
- caption 声明的误差线类型（SEM/SD/95% CI/range）与 `error_bar_type` 一致；
- 对数口径下 caption 明说 geometric mean + log10 回变换。

不一致时不要手改数值：回到 Step 2 用正确的覆盖参数重跑脚本。

### Step 5 · 完整性自检

- 四个文件都存在于 `/app/output`：`figure.svg`、`figure.png`（≥600 dpi）、`caption.txt`、`result.json`。
- `result.json` 可被 `json.load` 解析，`case_id` 非占位符。
- 图里每个完整可见的个体数据点、配对连线、误差线都已画出且未被坐标轴截断（脚本已自动加边距并在纵轴包含全部误差线上下界）。

## 复用

换一张 raw.csv/design.json，直接重跑 Step 1 的同一命令即可；规则不同时按 design.json 值自动切换，无需改脚本。需要强制口径时用 Step 2 的显式覆盖参数。

## 失败与异常

- **输入缺失**：找不到 raw.csv 或 design.json → 打印缺失路径，`result.json` 标 `partial` 并写明缺什么，不猜测。
- **列解析失败**：脚本打印缺失列名与 CSV 实际列名 → 用 `--value-col --group-col --subject-col …` 显式指定后重跑。
- **陌生误差线类型/口径字段**：脚本默认 SEM / linear，识别失败用 `--error-type` / `--scale` 覆盖。
- **配对无完备个体**：脚本会告警并继续使用空集过滤后的个体，如实反映于 n。