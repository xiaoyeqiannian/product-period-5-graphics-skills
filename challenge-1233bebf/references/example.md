# 最小调用示例（自包含合成样例）

> 本文件是**自包含的演示**，不是组织方案例，也不是正式结果。真实运行永远以 `/input/case.json`
> 和 `/input/task.md` 为准。下面的两条命令在本 skill 打包时应能复现（依赖 python3；PNG 额外依赖
> matplotlib，可选）。

## 1) 示意 case.json（真实题里由 `/input/case.json` 提供）

```json
{
  "case_id": "G02R01-demo",
  "output_contract": ["corrected_image", "modification_report"],
  "original_image": "/input/original.png",
  "nodes": [
    {"id": "EGFR", "label": "EGFR"},
    {"id": "RAS", "label": "RAS-GTP"},
    {"id": "RAF", "label": "RAF"},
    {"id": "MEK", "label": "MEK"},
    {"id": "ERK", "label": "ERK 转录激活"}
  ],
  "relationships": [
    {"from": "EGFR", "to": "RAS", "meaning": "激活"},
    {"from": "RAS", "to": "RAF", "meaning": "激活"},
    {"from": "RAF", "to": "MEK", "meaning": "磷酸化"},
    {"from": "MEK", "to": "ERK", "meaning": "磷酸化"},
    {"from": "ERK", "to": "EGFR", "meaning": "负反馈"}
  ],
  "target_layout": "horizontal"
}
```

## 2) 归一化成 graph.json（SKILL.md 第 5 步）

把 `relationships` 逐条落到 `edges`；`from/to/label` 逐字搬运；目标版面映射成 `orientation`。

```json
{
  "nodes": [
    {"id": "EGFR", "label": "EGFR"},
    {"id": "RAS", "label": "RAS-GTP"},
    {"id": "RAF", "label": "RAF"},
    {"id": "MEK", "label": "MEK"},
    {"id": "ERK", "label": "ERK 转录激活"}
  ],
  "edges": [
    {"from": "EGFR", "to": "RAS", "label": "激活"},
    {"from": "RAS", "to": "RAF", "label": "激活"},
    {"from": "RAF", "to": "MEK", "label": "磷酸化"},
    {"from": "MEK", "to": "ERK", "label": "磷酸化"},
    {"from": "ERK", "to": "EGFR", "label": "负反馈"}
  ],
  "orientation": "horizontal",
  "output": "corrected_graph.png"
}
```

## 3) 真实跑过的命令与输出

```bash
python3 scripts/correct_graph.py graph.json --out /app/output/
```

真实 stdout（demo 运行）：

```json
{"nodes": 5, "forward_edges": 4, "feedback_edges": 1, "edges_rendered": 5,
 "edges_missing_endpoints": 0, "orientation": "horizontal",
 "svg": "/app/output/corrected_graph.svg", "png": "/app/output/corrected_graph.png",
 "png_available": true}
```

产物：`corrected_graph.svg` 与 `corrected_graph.png`。SVG 内可核对的确定性事实：
- 5 个 `rect`（节点）、5 个 `polygon`（箭头尖）、4 条直箭头 + 1 条回环反馈箭头；
- 节点自左向右为 EGFR → RAS-GTP → RAF → MEK → ERK 转录激活，与正向关系一致；
- 反馈边 `ERK → EGFR` 走底部回环，箭头尖端指向 EGFR 一侧（方向正确）。
- 每条边的文字 label（激活/磷酸化/负反馈）都落在线上方，不压线。

## 4) 合同完整 result.json（真实运行后的形态）

```json
{
  "case_id": "G02R01-demo",
  "status": "complete",
  "outputs": {
    "corrected_image": "corrected_graph.png",
    "corrected_svg": "corrected_graph.svg",
    "modification_report": "modification_report.md"
  },
  "corrections": [
    {"node_or_edge": "NA(demo)", "issue": "演示用例直接按正确关系重绘", "from": "-", "to": "-"}
  ],
  "coverage": {
    "artifacts_read": ["/input/case.json"],
    "present": ["nodes", "relationships", "target_layout"],
    "absent": [],
    "unreadable": [],
    "reason": "演示用例：正确关系由输入给出，直接归一化渲染"
  },
  "change_records": [
    {"at": "step2", "change": "写 result.json 骨架"},
    {"at": "step7", "change": "correct_graph.py 渲染 corrected_graph.png/svg"},
    {"at": "step10", "change": "终检通过"}
  ],
  "uncertainty": []
}
```

## 5) 局限（如实声明）

- 演示用合成样例，非组织方案例；组织方案例的字段名（`nodes`/`relationships`/`target_layout` 等）
  可能不同，SKILL.md 第 2 步要求按**语义**匹配字段，不要死记键名。
- PNG 依赖 matplotlib 且要系统有 CJK 字体；无 matplotlib 时只有 SVG（仍可直接用），或走生图模型。
- 长文本/多语义标签的精细排版仍建议用 `references/prompt-template.md` 走生图模型微调。