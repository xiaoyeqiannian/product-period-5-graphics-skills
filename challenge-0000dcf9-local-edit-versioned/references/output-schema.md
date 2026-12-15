# result.json 参考契约（G03）

本文件是**模板**，不是对具体案例 output_contract 的替代。运行时必须以 `/input/case.json` 里的
`output_contract` 为准，逐字段产出，并补齐本模板列出的公共字段。

## 必须字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `case_id` | string | 直接从输入 `case.json` 复制，**禁止**占位符 / 伪造 id |
| `status` | string | `complete`（全部按 contract 完成）或 `partial`（缺材料/失败但已尽力） |

## output_contract 字段

- 输入的 `output_contract` 是 `{字段名: 类型}` 映射（类型常见 `string` / `array` / `number` / `object`）。
- result.json 顶层必须逐字段出现，值类型与提示一致：
  - `string` → 单字符串
  - `array` → JSON 数组
  - `number` → 数字（不要写成字符串）
  - `object` → JSON 对象
- 字段名原样保留（大小写、下划线），不要翻译、不要改名。

## 建议附带的公共字段（不强制，但利于对照评审）

```json
{
  "case_id": "<真实>",
  "status": "complete",
  "before": "before/figure_base.svg",
  "after": "figure_edited.svg",
  "comparison": "before_after.md",
  "change_log": [
    {
      "round": 1,
      "base_version": "v00",
      "target": "markerA",
      "change": "fill #d62728 -> #ff7f0e",
      "protected_ok": true,
      "verified": true
    }
  ]
}
```

- 路径一律相对 `/app/output/<case_id>/`。
- `change_log` 覆盖所有轮次，展示「基于哪一版底图 + 只改了什么 + 保护是否验证通过」，这是本题「连续版本保护」评分维度的直接证据。

## 红线

- 不得出现 `runtime-assigned`、`EXAMPLE-*` 之类占位 `case_id`。
- 不存在的外部链接 / 未真实生成的产物路径不得写入。
- 不写入任何账号、密码、令牌、API Key。