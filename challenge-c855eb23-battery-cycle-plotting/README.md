# 电池充放电与循环性能作图 Skill

可复用的电池测试数据作图 Skill：读取电池测试记录 CSV + 作图配置 JSON，识别
充/放电工步与循环，按活性物质量换算比容量，严格按配置计算指标，生成
`figure.svg` 与 `result.json`。

## 调用

```bash
python3 plot_cycles.py <数据.csv> <要求.json> <输出目录>
# 或
python3 scripts/plot_cycles.py <数据.csv> <要求.json> <输出目录>
```

## 输出

- `figure.svg` — 三面板电池性能图：电压-比容量充放电曲线、比容量-循环、
  库仑效率-循环。
- `result.json` — `case_id` + 逐循环 `charge/discharge_specific_capacity_mAh_g`、
  `coulombic_efficiency_pct`、`capacity_retention_pct`、缺失数据标记、所用配置。

## 配置键（别名容错）

| 用途 | 键（含别名） |
|---|---|
| 活性物质量 | `active_mass` / `活性物质量` / `mass` |
| 质量单位 | `mass_unit` / `质量单位`（g / mg / kg） |
| 目标循环 | `target_cycles` / `目标循环`（列表/`a-b`/逗号/`all`） |
| 保持率基准 | `retention_baseline` / `保持率基准`（默认 1） |
| 容量类型 | `capacity_type` / `容量类型`（默认放电比容量） |
| 库仑效率 | `coulombic_efficiency` / `库仑效率定义`（默认放电/充电） |
| 图宽 | `figure_width` / `目标图宽` |

## 支持的 CSV 列名变体

时间/电压/电流/容量/比容量/充电容量/放电容量/工步/循环/状态/温度 的中英文常见
命名（含括号单位），见 `scripts/plot_cycles.py` 顶部的别名表。缺失列会触发
状态列→电流符号→电压斜率三级回退，并在 `result.json.missing_data` 中记录。

## 校验

```bash
# contract-aware：按 /input/case.json 的 output_contract 校验 result.json
python3 scripts/final_check.py --case /input/case.json --result /app/output/result.json

# 固定必填字段校验（无 contract 时的兜底）
python3 scripts/validate_result.py /app/output/result.json
```

`final_check.py` 把 `case.output_contract` 归一成 JSON Schema，校验 `result.case_id`
与 case 一致、必填字段齐全且类型匹配。退出码 0=pass / 1=fail / 2=文件缺失。