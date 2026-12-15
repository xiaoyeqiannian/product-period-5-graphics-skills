# result.json 参考契约（G04 文字修正与中英双语排版）

本文件是**模板**，不是对具体案例 `output_contract` 的替代。运行期必须以 `/input/case.json`（若存在）里的 `output_contract` 为准逐字段产出，并补齐本模板的公共字段。

## 必含公共字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `case_id` | string | 直接从 `/input/case.json` 复制，**禁止** `runtime-assigned` / `EXAMPLE-*` 占位 |
| `status` | string | `complete`（全部按 contract 完成）或 `partial`（缺材料/失败但已尽力） |

## output_contract 字段

- 输入的 `output_contract` 是 `{字段名: 类型}` 映射（类型常见 `string` / `array` / `number` / `object`）。
- result.json 顶层必须逐字段出现，值类型与声明一致：
  - `string` → 单字符串（通常填**生成的文件相对路径**或核对结论文本）
  - `array` → JSON 数组（通常填逐标签核对记录）
  - `number` → 数字（不要写成字符串）
  - `object` → JSON 对象
- 字段名原样保留（大小写、下划线），不要翻译、改名。
- 不猜字段：先读 `/input/case.json` 拿到真实键名，再逐个填真实值。

## 建议附带的公共字段（不强制，利于对照评审）

G04 的四个评分维度（文字准确 / 语言版本 / 排版清楚 / 非目标图形不变）直接对应的证据字段，建议一并写入 result.json 顶层：

```json
{
  "case_id": "<真实 case_id>",
  "status": "complete",
  "figure": "figure_edited.svg",
  "language": "bilingual",
  "labels_check": [
    {
      "id": "label-1",
      "source_text": "Temprature (°c)",
      "corrected_text": "温度 (Temperature)\n°C",
      "language": "bilingual",
      "exact_match": true,
      "layout_ok": true,
      "position": "x=50 y=230"
    }
  ],
  "unchanged_graphics_check": true,
  "notes": "非 target <text> 之外的全部字节与底图逐字节一致"
}
```

- 路径一律相对 `/app/output/<case_id>/`。
- `labels_check`（若 contract 要求 array）逐标签记录：定位 → 原文 → 纠正串 → 语言 → 是否逐字符一致 → 排版/重叠核查结论，这是「文字准确 + 语言版本 + 排版」三维度的直接证据。
- `unchanged_graphics_check`（或等价字段）用「SVG 非文本节点逐字节对比 / 栅格逐像素对比」证明「不该改的图形保持原样」。

## 红线

- 不得出现 `runtime-assigned`、`EXAMPLE-*` 之类占位 `case_id`。
- 不存在的外部链接 / 未真实生成的产物路径不得写入。
- 不写入任何账号、密码、令牌、API Key。