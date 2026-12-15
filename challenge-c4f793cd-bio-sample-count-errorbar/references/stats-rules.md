# 统计规则参考（S04）

来源：赛题 task.md「统计处理规则」「输入材料与任务范围」原文。本文件是脚本 `make_plot.py` 实现口径的逐条依据，供运行期 Agent 核对。

## 1. 技术重复 → 个体级聚合（必须先做）

- 同一样本（独立个体）的多次技术重复，先按规定聚合，得到「个体级观测值」。
- 之后 n、中心值、误差线**全部在个体级计算**；绝不允许把技术重复条数当独立样本数。
- 聚合口径：
  - **linear**：算术均值 `mean(x)`。
  - **log**：先对原始测量取 `log10`，再做聚合（`mean(log10(x))` = 几何均值在 log 尺度上的值）。

## 2. 样本数 n

- n = 该组的**独立个体**数量（聚合到个体级后计）。
- 配对设计：先把数据转置成「个体 × 组别」矩阵，**任一条件缺失的个体整体剔除**（整行删除），再计 n。

## 3. 组中心值

- **linear**：个体级观测值的算术均值。
- **log**：个体级 log 观测值的均值，再 `10^` 回变换 = 几何均值 `10^(mean(log10(x_i)))`。

## 4. 误差线（个体级计算）

误差线类型由 design.json 声明，不自行选择：

- **SEM**：`sem = std(x, ddof=1) / sqrt(n)`。
- **SD**：`std(x, ddof=1)`。
- **95% CI**：`sem × t_{0.975, n−1}`（n>1；用 t 分布）。
- **range**：`(max − min) / 2`。

log 口径下，误差在 log 尺度计算，回变换得到非对称区间：

```
center_disp   = 10^center_log
error_low     = center_disp - 10^(center_log - e)
error_high    = 10^(center_log + e) - center_disp
```

图中纵轴、caption.txt、result.json 的数值一律用**回变换后的原单位**（error_low / error_high 为实际绘制区间），保证图文一致。

## 5. 图注一致性

英文 caption.txt 必须写明：每组 n、中心值类型（arithmetic mean / geometric mean）、误差线类型（SEM/SD/95% CI/range）、口径（linear / log10 back-transformed）、是否配对；这些数字必须与图中绘制的散点/中心/误差线、result.json 完全一致。

## 6. 能力边界

- 不做显著性检验（p 值），不推导新的科学结论，不自行选择新统计方法。
- 所有汇总规则来自 design.json；读不到就如实报错，禁止硬编码具体组名/数值。