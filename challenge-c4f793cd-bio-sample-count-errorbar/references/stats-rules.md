# 统计规则参考（S04）

本文件与 `make_plot.py` 实现口径一致，依据赛题 task.md 与维护者公开契约。

## 1. 技术重复 → 个体级聚合

按 `(group, unit)` 聚合，其中 `technical` 列标识技术重复（`technical=null` 时每个个体只有一条测量）。

- `linear`：个体级观测值 = 该个体全部有效测量值的算术均值。
- `log`：先对每个原始测量值取 `log10`，个体级观测值 = 有效 `log10` 值的均值；显示时回变换 `10^w`。

缺值标记（空、NA、NaN、`<LOD`、`<LOQ` 等）不参与聚合；全缺的个体不进入统计。

## 2. 组别与 n

- 只保留 `design.json` 的 `groups` 中列出的组，横轴按 `groups` 顺序。
- n = 组内独立个体数（不是技术重复条数）。
- `paired=true`：按个体 `unit` 跨组配对；缺少任一目标组的个体在所有组整体剔除。

## 3. 中心值

- `linear`：个体级观测值的算术均值。
- `log`：个体级 log10 观测值均值回变换 `10^mean(log10)` = 几何均值。

## 4. 误差线

`design.json` 的 `error_bar` 只支持：

- `SD`：个体级观测值（log 口径为 log10 值）的样本标准差，ddof=1。
- `SEM`：`SD / sqrt(n)`。
- `CI95`：`t_{0.975, n-1} * SEM`（t 分布，df=n-1；n=1 时误差为 0）。

log 口径下误差在 log10 尺度计算，回变换得到原单位非对称区间：

```
center = 10^mean_w
lower  = 10^(mean_w - e_w)
upper  = 10^(mean_w + e_w)
```

## 5. 图与图注

- 图中散点=个体级观测值；中心标记=center；误差线=[lower, upper]；配对连线连接同一个体跨组的点。
- 纵轴包含所有点与误差线上下界并留边距，不截断。
- 英文 `caption.txt` 写明唯一误差线类型、`unit_name`、每组 `n = <整数>`；有技术重复写 `technical`；log 口径写 `geometric`；配对写 `paired`。
- 不做显著性检验，不自行选择统计方法。
