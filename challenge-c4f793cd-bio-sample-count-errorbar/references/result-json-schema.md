# result.json 字段说明（S04）

静态评测实际读取 `figure.svg`、`figure.png`、`caption.txt`；S04 不使用 `case.json` 或 `output_contract`。`make_plot.py` 仍输出 `result.json` 记录同一份统计结果，便于人工与运行期核对，字段如下：

```json
{
  "scale": "linear",
  "paired": false,
  "error_bar": "SEM",
  "y_label": "Serum IL-6 (pg/mL)",
  "unit_name": "mice",
  "width_cm": 8.3,
  "n": {"Vehicle": 5, "LPS": 6, "LPS + Dex": 4},
  "center": {"Vehicle": 54.2, "LPS": 120.1, "LPS + Dex": 180.5},
  "error_lower": {"Vehicle": 51.1, "LPS": 113.0, "LPS + Dex": 170.2},
  "error_upper": {"Vehicle": 57.3, "LPS": 127.2, "LPS + Dex": 190.8}
}
```

- `n`：每组独立个体数（int）。
- `center`：每组中心值（原单位；log 口径为几何均值）。
- `error_lower` / `error_upper`：每组误差线在原单位下的下/上界（log 口径为非对称区间）。
- `error_bar`：`SD` | `SEM` | `CI95`；`scale`：`linear` | `log`。

红线：不硬编码组名/样本名/数值，不写账号/令牌/API Key。
