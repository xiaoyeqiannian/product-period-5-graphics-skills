# figure-local-edit-versioned — 科研插图「局部修改与连续版本保护」Skill

可复用 Skill，指导 AI 对科研插图只做**局部修改**（改一个对象的颜色/材质/形状，或替换素材），
同时**保护其他内容不变**，并在**连续多轮修改**时正确选用底图版本、完整继承此前已确认的修改。

## 入口与分工

| 文件 | 作用 |
|---|---|
| `SKILL.md` | 入口（含 `name`/`description` YAML frontmatter），完整操作步骤与判断规则 |
| `scripts/svg_local_edit.py` | 字节级 SVG 局部编辑工具（stdlib only）：`locate` / `edit` / `replace` / `verify` / `render` |
| `references/svg-editing-guidelines.md` | SVG 目标定位、材质/形状/替换的编辑对照表、保护范围核实 |
| `references/output-schema.md` | result.json 契约模板（以输入 output_contract 为准） |
| `SUBMISSION.md` | 评审说明（好任务 / 好作品 / 好效果） |
| `README.md` | 本文档 |

## 如何调用（运行时）

评测机把 Skill 挂载到 `/skills/weekly-skill`，输入在 `/input/case.json` + `task.md`。AI 按 `SKILL.md`
的步骤：读取输入 → 重建版本链 → 定位目标 → 用 `scripts/svg_local_edit.py` 应用局部编辑 → `verify`
断言保护区字节不变 → 渲染预览 → 落 `/app/output/<case_id>/` 产物与 `result.json`。

```bash
# 本地自测最小示例
python3 scripts/svg_local_edit.py locate fig.svg --id markerA
python3 scripts/svg_local_edit.py edit fig.svg --id markerA --set fill=#ff7f0e
python3 scripts/svg_local_edit.py verify fig_edited.svg fig.svg --target markerA --protect axis --protect curve
python3 scripts/svg_local_edit.py render fig_edited.svg -o preview.png   # 有 cairosvg 时
```

## 输入 / 输出

- **输入**：原图（SVG 或光栅）、目标对象或修改区域说明、具体修改说明、保护范围、需要使用的底图版本；必要时随附替换素材。
- **输出**：真实修改后的图（可编辑 SVG + 可选 PNG 预览）、修改前后对照、简明修改记录（`change_log.md` + `versions/registry.json`）、符合 output_contract 的 `result.json`。

## 适用与不适用

- 适用：图内**对象级**局部修改（颜色/材质/形状/素材替换）与**多轮版本衔接**。
- 不适用：成组文字与语言版本排版（归 G04）；凭空创造原图不存在的实验细节（禁止）。