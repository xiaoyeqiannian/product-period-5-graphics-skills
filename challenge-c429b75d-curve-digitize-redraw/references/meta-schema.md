# meta.json 处理约定（digitize.py 防御解析）

本文件说明 `digitize.py` 如何理解 meta.json，以及调理非标准结构时用的规范字典形状。
运行时的真实 meta.json 结构以平台提供为准；脚本对常见字段名做别名匹配，尽量少依赖精确键名。

## 规范字典（canonical）

```json
{
  "case_id": "字符串（写进 result.json）",
  "chart_type": "line | bar",
  "title": "可选，图标题",
  "x_axis": {"label": "…", "type": "linear", "min": 0, "max": 10, "ticks": [0,2,4,6,8,10]},
  "y_axis": {"label": "…", "type": "linear | log | ratio", "min": 0, "max": 100, "ticks": [0,20,40,60,80,100]},
  "series": [
    {"name": "alpha", "color": "#1f77b4", "type": "line"},
    {"name": "beta",  "color": "#d62728", "type": "bar"}
  ],
  "output_contract": { "字段名": "类型" }
}
```

## 字段别名（脚本自动识别）

- **case_id**：`case_id` / `case` / `id` / `caseId` / `task_id`
- **chart_type**：`chart_type` / `plot_type` / `chart` / `kind` / `graph_type` / `figure_type`
- **轴对象**：`x_axis`/`y_axis` 或 `xaxis`/`yaxis` 或 `axes`/`axis` 内的 `x`/`y`
- **轴属性**：
  - 名称：`label` / `name` / `title` / `axis_name` / `ylabel` / `xlabel` / `unit` / `caption`
  - 类型：`type` / `scale` / `axis_type` / `scale_type` / `kind`（含 `log`→对数，`ratio|height|proportion|normalized|frac`→高度比，其余→线性）
  - 范围：`min|min_value|lower|lo|start|xmin|ymin|vmin` 与 `max|max_value|upper|hi|end|xmax|ymax|vmax`；或 `limit|limits|range|domain|bounds`（二元列表）
  - 刻度：`ticks` / `tick_values` / `tick_labels` / `tick_positions` / `values` / `breaks` / `major_ticks`（数值列表、字符串标签列表，或 `{value,label}` 字典列表）
- **系列**：`series` / `datasets` / `lines` / `curves` / `bars` / `data_series` / `plot_series` / `traces` / `groups` / `categories`（也支持 name→spec 的字典形态）
  - 名称：`name` / `label` / `id` / `series_name` / `legend` / `legend_label` / `group`
  - 颜色：`color` / `colour` / `stroke` / `hex` / `line_color` / `fill`（`#rgb`/`#rrggbb`/`rgb(r,g,b)`/常见英文名）
  - 类型：`type` / `style` / `chart` / `kind` / `geom`（含 `bar|column|hist`→竖棒，`scatter|point|dot`→点，其余→折线）
- **output_contract**：`output_contract` / `outputContract` / `outputs` / `contract` / `result_fields`

## 轴类型语义

- `linear`：`v = vmin + (vmax-vmin) * (px - x0)/(x1 - x0)`（横轴）；纵轴 `v = vmin + (vmax-vmin) * (y1 - py)/(y1 - y0)`。
- `log`：纵轴对数插值 `v = 10^(lg(vmin) + (lg(vmax)-lg(vmin)) * (y1-py)/(y1-y0))`，`vmin` 被夹到 >0。
- `ratio`（按坐标框高度比例表示纵轴）：`v = (y1 - py)/(y1 - y0)`（0 在框底、1 在框顶）；若 meta 给了数值 min/max 则按线性映射到该范围。

## 颜色像素判定与图例/网格线去除

1. 框内前景 = 非近白（min 通道 < 232）且「饱和 (max-min) ≥ 30 或较暗 (max ≤ 160)」——既保留全饱和色（如橙 R=255），又排除白底、坐标轴反走样灰 (~212) 与浅灰网格线。
2. 每个前景像素按「到各系列颜色的最近邻」分到系列，距离 > 130 视为噪声丢弃。
3. 图例色块/散点去除：折线按「连通分量在 x 向跨度 ≥ 12% 框宽」保留（图例色块跨度小被丢弃）；竖棒按独立色块的横纵截面中位数估计四边，CSV 记录中心横坐标与棒顶值，SVG 保留可见底边与宽度。系列 type 或 chart_type 优先于整图类型。请检查同色图例是否误收、相接竖棒是否合并。

## 已知限制

- 接近白的系列（如 `#eeeeee`）与浅灰网格线同亮度的系列可能被漏掉或混入噪声；此类图请如实标记 partial。
- 极低分辨率、严重水印/压缩伪影会降低提取精度。
- 图例若与某根棒在 x 上重叠且色块高度接近棒高，竖棒顶可能被抬高；脚本按独立色块估计边界，相接时需人工核对。