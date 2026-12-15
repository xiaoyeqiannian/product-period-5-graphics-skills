# preflight.json / result.json 口径

## preflight.json

顶层字段：`file_name`、`format`、`all_pass`(bool)、`checks_passed`、`checks_total`、
`file_size_bytes`、`dpi`、`color_mode`、`width_in`、`height_in`、`edge_clipping`(list/None)、
`edge_clipping_note`、`readable`、`checks`(list)。

`checks` 每项：`{"indicator", "required", "measured", "pass", ["note"]}`。
`pass` 判定容差：物理尺寸 ±1%（下限 0.02in）；TIFF dpi ±1；像素尺寸 ±2px；线宽 ±10%（下限 0.15pt）。
所有 `measured` 来自对真实生成文件/Figure 的回读，不回声 required。

## result.json

含真实 `case_id` + 覆盖 `output_contract` 全部字段 + 通用字段：
`status`(complete/partial)、`exported_file`、`format`、`all_pass`、`checks_passed`、
`checks_total`、`file_size_bytes`、`physical_size_in`、`dpi`、`color_mode`、`transparent`、
`font_embedded`、`preflight`(摘要)。

`output_contract` 未命中的字段由脚本/Agent 按其类型回填真实值（string→文件名或格式、
boolean→all_pass、number→file_size、array→checks、object→{all_pass}），并在 SKILL.md 要求
Agent 最终逐字段核对补齐。