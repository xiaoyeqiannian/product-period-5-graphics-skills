# 生物实验样本计数与误差线（S04）· 可复用 Skill

把原始测量按实验设计统计作图，核心原则：**先聚合技术重复到独立个体层级，再算 n / 中心值 / 误差线**，保证散点、样本数、均值/几何均值与英文图注完全一致、图中元素完整可见。

## 用法

```bash
python3 make_plot.py <raw.csv> <design.json> <输出目录>
```

产物（写入输出目录）：

- `figure.svg` —— 矢量统计图稿
- `figure.png` —— 600 dpi 位图统计图稿
- `caption.txt` —— 英文图注
- `result.json` —— case_id + 完整统计（n_per_group / mean_per_group / error_*_per_group / 口径）

## 输入约定

- `raw.csv`：长表，含组别列、独立个体列、技术重复列、测量值列（列名内容不限，脚本按设计文件解析）。
- `design.json`：声明组别列、个体列、技术重复列、测量值列、是否配对、误差线类型（SEM/SD/CI/range）、linear/log 口径，可选组顺序/坐标轴标签/标题/case_id。字段名见下方别名表。

## 统计规则（与题面一致）

1. 同一独立个体的技术重复先聚合：linear=算术均值；log=先 `log10` 后聚合（=几何均值），等级尺度统计完再回变换显示。
2. 配对设计：pivot 出「个体×组别」矩阵，任一条件缺失的个体整体剔除；个体间画连线。
3. n = 独立个体数量（每组）。
4. 组中心：linear=算术均值；log=几何均值 `10^mean(log10)`。
5. 误差线：在个体级求 SEM / SD / 95% CI（t 分布，df=n−1）/ range；log 口径先算 log 尺度误差、回变换为非对称区间。

## 失败与兜底

列解析失败时脚本打印缺失列与 CSV 实际列名；用显式覆盖参数重跑：

```bash
python3 make_plot.py raw.csv design.json out \
  --value-col V --group-col G --subject-col S --replicate-col R \
  --paired --scale log --error-type sem --case-id CASE --group-order A,B
```

## 别名匹配（design.json 字段名，大小写/分隔符不敏感）

| 语义 | 可识别字段名示例 |
|---|---|
| 测量值列 | value, measurement, response, y, intensity, concentration, expression, count, od, absorbance, fluorescence, … |
| 组别列 | group, condition, treatment, factor, genotype, strain, dose, timepoint, arm, … |
| 个体列 | subject, sample, individual, animal, patient, donor, specimen, id, biological_replicate, … |
| 技术重复列 | replicate, rep, technical_replicate, repeat, … |
| 配对 | paired, paired_design, is_paired, … |
| 误差线 | error_bar, error_type, sem/sd/ci/range, … |
| 口径 | scale, log_scale, transform, … |

## 说明文档

- 详见 `SUBMISSION.md`（好任务 / 好作品 / 好效果）与 `references/`。