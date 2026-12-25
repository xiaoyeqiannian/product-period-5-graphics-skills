---
name: relationship-graph-arrow-layout
version: 1.0.0
description: Correct the arrows and rearrange the layout of an existing relationship graph (mechanism / framework / flow diagram). Reads the source image and the ground-truth node & relationship list from /input, extracts every node, label, edge and arrow direction, diffs the image against the given relationship list, fixes wrong arrow directions and wrong endpoints, re-arranges the board to the required orientation (horizontal or vertical) without deleting any node, label or relationship, and writes the corrected image, a modification report, and a contract-complete /app/output/result.json. Use this when the task is "关系图的箭头校正与版面重排" (relationship-graph arrow correction and layout rearrangement) or any science-figure whose arrows are mis-connected or mis-oriented.
---

# 关系图的箭头校正与版面重排

把一张已有的关系图（流程图 / 框架图 / 机制示意图）改成**箭头连对、方向正确、节点标签完整、版面清楚、可直接使用**的图稿。`/input` 只读，`/app/output` 是交付目录。

## 硬规则（违反即扣分）

1. 正确关系**完全由输入给出**：不猜作用、不发明机制、不自己判断新的科学结论。
2. **不得靠删除节点、标签或关系来腾空间**。输入里出现的每个节点、每条关系、每个文字标签都必须完整保留。
3. 版式（横版/竖版）和允许修改范围以输入的「目标版面要求」为准；没有明说的，默认只允许：改箭头端点、改箭头方向、平移节点、微调文字位置。
4. `result.json` 始终自带 `case_id`（逐字节照抄）加上 output_contract 的**每一个**字段；它从第 2 步起就存在，之后每次改动都重写，全程可解析 JSON。一个没留下结构化 result 的运行得 0 分。
5. 只在 `/app/output` 和 `/app/work` 下写；`/input` 不写。不造数据、不填 0 冒充结果、不把推断写成原文。

## 固定开场——先读合同，再动手

**第 1 步 · 读合同。** 完整读 `/input/case.json` 和 `/input/task.md`，再看 `environment/resources.yaml`（若存在）。copy `case_id` 逐字节。合同字段 = `output_contract` 是数组时取每个字符串；是对象时取它的 keys 加上 `required`/`fields` 里的每个字符串。

**第 2 步 · 定位语义字段。** 从 case.json 里找到并记录（字段名随题变化，按语义匹配，别死记键名）：
- 原图（`image`/`figure`/`graph`/`input` 下的 png/jpg/svg 路径，或 base64）；
- 节点清单（每个节点的 id 与显示文字 label）；
- 关系清单（`source→target`，每条的方向与含义/动作 label，如「激活/抑制/促进/上调/结合」）；
- 目标版面（横版 horizontal / 竖版 vertical，或具体排布）；
- 允许修改范围。

**第 3 步 · 先写骨架。** 写出 `/app/output/result.json`：`case_id`、`status: "partial"`，以及所有合同字段的合法空壳（`[]`、`{}`、`"unknown"`）。保持文件全程可解析。

若第 1 步读不到合同，仍写一个可解析 result：可恢复的 `case_id`、`status: "input_error"`、把精确错误写入 reason/coverage 字段。

## 主流程

**第 4 步 · 盘点输入。** 列 `/input` 全部文件。找到原图；用视觉把图看懂，逐项记录**图里现在**有什么：每个节点（id + 文字）、每条连线（从哪个节点到哪个节点、箭头指向谁、线上/箭头旁有没有含义文字）、版式方向。读不清的标 `unreadable`，不要空着。

**第 5 步 · 建立真值模型。** 用输入的关系清单建 `graph.json`（固定 schema，脚本直接吃）：
```json
{
  "nodes": [{"id": "A", "label": "节点文字"}],
  "edges": [{"from": "A", "to": "B", "label": "激活"}],
  "orientation": "horizontal",
  "output": "corrected_graph.png"
}
```
- `orientation` 取 `horizontal`（节点自左向右、箭头指向右）或 `vertical`（自上而下、箭头指向下）；以输入目标版面为准。
- 输入的「方向与含义」逐条落到 `edges[].from/to/label`；含义文字必须和输入一致，**逐字**保留。

**第 6 步 · 算修正清单。** 把「图里现在」和真值模型逐条对：
- 端点错（应 A→B，图里连成 A→C 或 C→B）；
- 方向反（图里 B→A，应为 A→B）；
- 少线 / 多线 / 含义文字错或漏；
- 节点、文字位置挤在一起、互相遮挡、连线交叉。
每次修正写一条 `{问题, 位置, 改为}`，最后汇总进 result 的修正清单。

**第 7 步 · 重排并生成图稿。** 优先用确定性的脚本（箭头方向零误差）：

```bash
python3 scripts/correct_graph.py graph.json --out /app/output/
```

脚本按 orientation 做分层布局（保证箭头端点与方向严格等于真值）、不重叠排节点、给每条边画箭头、把含义文字放在线旁不压线。若 python3 或脚本跑不通（或字体把中文渲染成方框、或输入明确要求用生图模型改原图风格），**改用生图模型**：把第 5 步真值模型和第 6 步修正清单喂进去，提示词用 `references/prompt-template.md` 的模板，逐条列出「每个节点+文字、每条边+方向+含义、目标版式、不得删内容」，并在同一张图里完成修正，不要只给文字建议。

**第 8 步 · 校验（做完了必须再看一眼）。** 用视觉重开生成图，逐项打勾：
- 每个输入节点都在，文字与输入**逐字**一致；
- 每条关系都在，方向、端点与真值一致（箭头尖指向 `to` 节点）；
- 无节点/文字互相遮挡、无线交叉压字；版面方向符合目标；
- 没有新增或丢失任何内容。
不通过就回到第 7 步重画，最多 3 轮；仍不行就把最接近的一版落地，并在 result 里如实写 `uncertainty`。

**第 9 步 · 写交付物。** 全部写到 `/app/output/`：
- 修正后图稿：`corrected_graph.png`（或输入约定的文件名；有 SVG 也一并留 `corrected_graph.svg`）；
- 修改说明：`modification_report.md`，逐条列出上面每个修正（原样 → 改成），并说明版式如何重排；
- `result.json`：`case_id`、`status`（见下）、每个 output_contract 字段 + 语义字段（`outputs`、`corrections`、`coverage`、`change_records`）。合同字段之外出现的字段用 task.md 描述后的诚实结构化值，不要漏、不要省。

**第 10 步 · 终检。** `result.json` 可解析；`case_id` 逐字节等于输入；合同字段一个不缺；图稿文件真实存在且非空；修改说明逐条对应修正清单。修完再停。

## 状态与异常分支

| 情况 | status | 写什么 |
|---|---|---|
| 全部修正完成、校验通过 | `complete` | 每个合同字段 + `outputs`/`corrections` 全量 |
| 原图读不清 / 关系清单字段缺失 / 字体无法渲染中文但仍生成图稿 | `partial` | 逐项 `unreadable`/`absent` + 具体位置 |
| case.json 不可解析 | `input_error` | 可恢复 case_id + 精确错误 |
| 输入没给关系清单或图 → 无法建立真值 | `insufficient_evidence` | 说明缺什么、不能靠猜补 |

## 字段形状（合同没命名时也照此写，供裁判核对）

- `case_id`(string，逐字节)、`status`(`complete|partial|insufficient_evidence|input_error`)
- `outputs{}`：`{"corrected_image": "...", "modification_report": "..."}`
- `corrections[]`：`{"node_or_edge": "...", "issue": "...", "from": "...", "to": "..."}`
- `coverage{}`：`{"artifacts_read": [...], "present": [...], "absent": [...], "unreadable": [...], "reason": "..."}`
- `change_records[]`：`{"at": "...", "change": "..."}`；`uncertainty[]`(strings)
- `references/output-schema.json` 是这份形状的 JSON Schema；有 python3+jsonschema 时校验并把结果写进 `change_records`。

## 最小调用示例

`references/example.md` 给了一个自包含的合成样例：一段示意 `case.json`、对应 `graph.json`、真实跑过的一条命令、脚本真实输出，以及最终的合同完整 `result.json`。它标注为演示，不是组织方案例；真实运行永远以 `/input/case.json` + `/input/task.md` 为准。用示例确认接口后，固定案例照同一套步骤跑。

## 为什么这样能拿分

箭头连错/画反的根因是「照着旧图描」而不是「照着真值关系画」。所以流程强制：先把输入给的正确关系落成一份机器可读的 `graph.json`，再用它渲染——箭头端点和方向**不可能**再错；分层布局把节点、文字排开，天然消掉遮挡与交叉；「不得删内容」的硬规则保证完整性；「先写合同骨架、逐步改写、终检」保证 result.json 永远齐全可解析。