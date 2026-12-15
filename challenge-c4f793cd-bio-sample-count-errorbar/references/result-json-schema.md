# result.json 参考契约（S04）

本文件是模板，不是对具体案例 `output_contract` 的替代。运行期必须以 `/input/case.json`（若存在）里的 `output_contract` 为准逐字段产出，并补齐本模板的公共字段。

## 必含字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `case_id` | string | 真实案例 id（来自 `/input/case.json` 或 design.json）；禁止 `runtime-assigned`/`EXAMPLE-*` 占位 |
| `status` | string | `complete`（全部按 contract 完成）或 `partial`（缺材料/失败但已尽力） |

## 统计字段（脚本自动生成，全部与图、caption 一致）

以下 `*_per_group` 的键为组名、值为数字：

- `n_per_group`：每组独立个体数（int）。
- `mean_per_group`：每组中心值（原单位；log 口径=几何均值）。
- `error_per_group`：每组误差（工作尺度：linear=原单位，log=log10 单位）。
- `error_low_per_group` / `error_high_per_group`：每组误差线在原单位下的下/上界（log 口径为非对称区间）。
- `center_type`：`arithmetic_mean` | `geometric_mean`。
- `scale`：`linear` | `log`；`error_bar_type`：`sem`|`sd`|`ci`|`range`；`paired`：bool。
- `groups`：组名列表；`*_column`：解析出的列名。

## output_contract 字段

- 输入的 `output_contract` 是 `{字段名: 类型}` 映射（string/array/number/object）。
- 若脚本能识别字段语义（含 n/mean/center/error/sem/sd/ci/caption/figure 等关键字），会自动填入并写入 `result.json` 的 `output_contract` 块；识别不出的字段由运行期 Agent 按 Step 3 从 `*_per_group` 取值补齐。
- 字段名原样保留（大小写、下划线），类型与声明一致，值取自真实产物、不编造。

## 示例

```json
{
  "case_id": "s04-case-01",
  "status": "complete",
  "center_type": "geometric_mean",
  "scale": "log",
  "error_bar_type": "sem",
  "paired": false,
  "groups": ["WT", "Mutant"],
  "n_per_group": {"WT": 4, "Mutant": 4},
  "mean_per_group": {"WT": 336.239, "Mutant": 168.1195},
  "error_low_per_group": {"WT": 205.7, "Mutant": 102.8},
  "error_high_per_group": {"WT": 549.6, "Mutant": 274.8}
}
```

## 红线

- 不出现占位 case_id；不存在的外部链接/未真实生成的文件路径不写入。
- 不写入任何账号、密码、令牌、API Key。