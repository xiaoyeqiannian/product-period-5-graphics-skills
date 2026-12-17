---
name: figure-local-edit-versioned
version: 1.3.0
description: Local, surgical edits to scientific figures with strict protected-scope preservation and continuous multi-round version tracking. Use when a task asks to change the color, material, or shape of a specific object/region in a figure (SVG or raster) without altering anything else, and/or to chain several rounds of edits onto a specified base version without losing previously confirmed changes.
---

# 科研插图局部修改与连续版本保护（G03）

只改指定的一个对象/区域（颜色 / 材质 / 形状 / 素材替换），其余内容**逐字节保持原样**；连续多轮修改时，每轮严格基于输入指定的底图版本，并完整继承此前已确认的修改。

## 铁律（优先级最高，条条都要遵守）

1. **只改目标，其余原样**：编辑只落在目标对象/区域所在的子串/像素上，绝不整图重渲染、重导出、重序列化。评分看的就是「不该改的地方是否保持原样」。
2. **逐轮继承、认准底图**：每轮 =「复制输入指定的底图版本文件 → 只应用本轮这一处改动 → 产出新版本文件」，绝不改原图后手工重放前几轮、绝不拿「最新版」顶替显式指定的底图版本。
3. **先读再改**：一切判断基于实际读到的 `/input` 文件内容，不得凭文件名或标签脑补科学内容；不得凭空捏造/恢复原图中不存在的实验细节。
4. **契约必达**：`result.json` 含**真实 `case_id`**，并严格覆盖 `/input/case.json` 里 `output_contract` 声明的**全部**字段（字段名、类型一致，不重命名、不删减）；不写占位 id、不写伪造路径、不写未做的检查。

## 运行环境与路径（先确认，再动手）

- 入口 `/app/submission/SKILL.md`；Skill 文件同时挂载在 `/skills/weekly-skill`；工作目录 `/app/work`；结果目录 `/app/output`。
- **脚本定位**（按顺序探测，找到后沿用；`/skills/weekly-skill` 是 task.md 写的实际挂载位置，`/app/submission` 是入口所在位置）：

```bash
SKILL_DIR=""
for d in /skills/weekly-skill /app/submission; do
  [ -f "$d/scripts/svg_local_edit.py" ] && SKILL_DIR="$d" && break
done
[ -z "$SKILL_DIR" ] && SKILL_DIR=$(dirname "$(find /skills /app -name svg_local_edit.py -type f 2>/dev/null | head -1)" | sed 's#/scripts##')
SKILL_SCRIPT="$SKILL_DIR/scripts/svg_local_edit.py"
DRIVER_SCRIPT="$SKILL_DIR/scripts/run_case.py"
ls -l "$SKILL_SCRIPT" "$DRIVER_SCRIPT" || echo "SCRIPT NOT FOUND -> 按同款规则手工只改目标子串（见失败处理）"
```

- 之后的一切调用都用 `python3 "$SKILL_SCRIPT" ...` 或 `python3 "$DRIVER_SCRIPT" ...`。**不要用相对路径** `scripts/...`（工作目录是 `/app/work`，相对路径找不到脚本）。

## 输入（固定路径，全部读完再动手）

- `/input/case.json` —— 真实 `case_id`、`files`（输入文件清单）、`output_contract`（结果字段契约），以及本任务的局部修改/多轮结构（见下）。
- `/input/task.md` —— 任务说明，可能有额外要求或约束。
- `/input/<files 里的各路径>` —— 原图（SVG 优先；可能有多个版本文件）、替换素材、底图/区域说明等。

## 发现 case.json 的 G03 结构（防御式，字段名可能随案例变）

逐字段读完 `/input/case.json`，**不要假设固定 key**。收集以下概念（哪个 key 承载哪个概念以实际文件为准，N/A 就从 `/input/task.md` 与文件补齐）：

| 概念 | 可能出现的 key（示例） |
|---|---|
| 本轮底图 | `base` / `base_version` / `base_figure` / `parent_version` |
| 目标对象/区域 | `target` / `target_id` / `object` / `region`（id 或自然语言+颜色/位置描述） |
| 修改指令 | `modification` / `edit` / `change`（颜色/材质/形状/替换素材 + 参数） |
| 保护范围 | `protect` / `protected` / `keep`（id 列表 / 区域 / 「其余全部」） |
| 轮次与版本依赖 | `turns` / `rounds` / `steps`（第几轮、基于哪一版底图） |
| 结果契约 | `output_contract`（result.json 必须输出的字段名与类型） |

把解析出的「本轮 base / target / modification / protect / output_contract」写进 `/app/work/<case_id>/plan.json`，供后续每一步回看；解析遇到歧义时，把理由写进 `run_log.jsonl` 与 `change_log.md`。

## 步骤

### 0. 首选：一键驱动（确定性跑完全程，然后核对契约）

先把机械部分交给脚本，减少手工多命令出错：

```bash
python3 "$DRIVER_SCRIPT" /input/case.json /app/output --work /app/work
```

- 返回码 `0`：脚本已按输入逐轮应用字节级修改、逐轮 `verify` 保护、写好 `/app/output/` 的修改图 `figure_edited.svg`、前后对照 `before_after.md`、修改记录 `change_log.md` 和一份**尽力而为**的 `result.json`。**不要直接交付**：跳到第 9 步，逐字段核对 `result.json` 是否覆盖 `output_contract` 全部字段并修正取值。
- 返回码非 `0`（stdout 含 `MANUAL_NEEDED` 或 `DRIVER_PARTIAL`）：脚本已把「哪个字段/哪一轮解析不了」写进返回值与 `_driver_summary.json`。**不要信任残缺产物**，照下面的 1–10 步手工做，用「发现 case.json 的 G03 结构」那张表把字段对齐。
- 驱动脚本覆盖的情况：`rounds/steps/edits` 结构、`target/object` 定位、`modification/change`（颜色/形状/替换素材）、`protect/keep`（id 列表或 `all-except-target`）。覆盖不了就诚实降级，绝不硬猜。

### 1. 读取输入，重建版本链

- `ls -R /input`；读 `case.json`、`task.md`、每一张图（`.svg` 优先）与替换素材/说明文件。
- 在 `/app/work/<case_id>/versions/` 记录版本链 `registry.json`：每项 `{version_id, base_version, round_index, source_file, targets, summary}`。
- **底图严格按输入选**：输入给版本 id → 从输入版本目录（或自己 `versions/` 仓库）取回那一版；输入给底图文件 → 复制该文件。禁止用「最新版」顶替显式指定的 base。

### 2. 确定目标与保护范围

- 从 `case.json` 提取精确目标（id / 区域 / 自然语言描述）与保护范围。
- 写 `plan.json`：`{case_id, base_version, target, modification(kind+params), protect(explicit list 或 "all-except-target"), output_contract(逐字复制)}`。

### 3. 定位目标（SVG）

```bash
python3 "$SKILL_DIR/scripts/svg_local_edit.py" locate FIGURE.svg --id TARGET_ID
```

- 优先用 `case.json` 给的 id。只给自然语言描述时，在 SVG 里按 **`id` / `data-label` / `inkscape:label` / `label` / `name`**，其次按**颜色值 / 坐标位置 / 附近 `<text>` 标注**定位，把「为什么选它」写进 `change_log.md`。
- 多个元素命中（如数据点 + 图例同色块）：只有指令明确点名的那一个才改，其余列入歧义并 `partial` 说明。

### 4. 应用修改（SVG，字节级）

- **颜色**：`python3 "$SKILL_DIR/scripts/svg_local_edit.py" edit F.svg --id TARGET --set fill=#RRGGBB`（`stroke`、`stroke-width`、`opacity` 时补）；命令里的值=输入指定的真实值。
- **材质/表面**：编辑目标的 `fill` 引用的 `<linearGradient>/<radialGradient>/<pattern>` 的对应 `stop`/属性，或目标自身的 `fill-opacity`/`filter`；只动目标专属的那份材质定义。
- **形状**：改目标几何属性（`d`/`points`/`cx,cy,r`/`width,height`/`transform`）为指定值；给了精确新形状时用整棵子树替换。
- **素材替换**：`python3 "$SKILL_DIR/scripts/svg_local_edit.py" replace F.svg --id TARGET --with ASSET.svg --src-id SRC_ID` —— 用素材 SVG 里 `SRC_ID` 的整棵子树替换目标子树，其余文件不动；脚本会**自动保持目标原位置**（当素材 `SRC_ID` 的位置中心与目标中心不一致时，用 `<g transform="translate(dx,dy)">` 把素材平移到目标中心；中心能确定时才平移，确定不了就原样替换，绝不乱猜）。尺寸明显不一致时按第 5 步 diff 复核后手工补 `scale`。

每次编辑后立刻 **verify**（见下）。

### 5. 验证保护（SVG）

- 保护范围是 **id 列表**：

```bash
python3 "$SKILL_DIR/scripts/svg_local_edit.py" verify F_edited.svg F_base.svg \
  --target TARGET --protect p1 --protect p2 ...
```

- 保护范围是 **「除目标外全部」** 或**区域坐标**：直接对 `F_base.svg` 与 `F_edited.svg` 做整文件 diff，确认差异只落在目标 id 的子串内（区域坐标时确认差异只落在该坐标范围内）。
- `protected_bad > 0`（或 diff 出现目标外的变化）→ 撤销重做，绝不允许带着保护污染交付。
- 子树 `replace` 后目标旧 id 消失：verify 的目标检查改为「旧 id 消失 + 新 id（素材 src-id）出现 + 所有 `--protect` id 仍逐字节一致」。

### 6. 渲染预览（尽力而为）

```bash
python3 "$SKILL_DIR/scripts/svg_local_edit.py" render F_edited.svg -o figure_preview.png
```

- 依运行环境 `environment/resources.yaml` 的可用工具（browser-automation / office-renderer / cairosvg / rsvg）谁有谁用；渲染不出就如实标注「未渲染/原因」，**不编造预览文件**，SVG 照常交付。

### 7. 连续多轮衔接（版本保护）

- 一轮 = 一处修改 → 一个新版本文件 `/app/work/<case_id>/versions/v01.svg`、`v02.svg`…（确定性递增命名）。
- 每轮从**输入指定的 base**（常是上一轮的 confirmed 输出）复制为起点，只应用本轮这一处改动；再把当前版镜像到 `/app/output/`。
- 每轮追加 `versions/registry.json` 与 `change_log.md`（一行一轮：`version, base_version, target, change, protect_verified, diff_summary`）。

### 8. 光栅回退（仅当无 SVG 提供）

- 用输入给的区域坐标/掩码构造 mask，`result = base`，只把目标像素写进 `result[mask]`，保证 `result[~mask] == base[~mask]` 逐位一致。
- 用 PIL/numpy；无可用 mask/坐标时不猜，`partial` 并说明原因。

### 9. 落产物（统一写在 `/app/output/`）

- `result.json`（**直接在 `/app/output/result.json`**）：`case_id` + output_contract 全部字段（值=真实产物路径/项数/状态）+ `status`(`complete`|`partial`) + `change_log` 数组。字段类型对齐 output_contract（string/array/number/object）。
- **output_contract 两种形态都要认**（以实际读到的为准）：
  1. 扁平映射：`"output_contract": {"modified_figure": "string", "change_log": "array", ...}` → 逐个 key 以给定类型产出。
  2. JSON-Schema 形态：`"output_contract": {"type":"object", "required":[...], "properties":{...}}` → 必填字段取 `required` 数组，类型取 `properties.<字段>.type`。
  两种形态下都**必须逐字段出现**，字段名原样保留；`case_id` 永远是真实值（禁止占位）。
- 修改后的**图稿文件**直接放在 `/app/output/`（如 `figure_edited.svg`），路径与 result.json 里 output_contract 相关字段的取值一致。
- **前后对照** `before_after.md`（before/after 各自标清哪张是改前、哪张是改后，附逐字节 diff 摘要）。
- **修改记录** `change_log.md`（每轮 base_version/target/change/protect_verified）与 `/app/work/<case_id>/versions/registry.json`。

### 10. 收尾自检（缺一不可）

- `python3 -c "import json;json.load(open('/app/output/result.json'))"` 能解析；`case_id` 真实非占位；output_contract 字段**无缺失**。
- 最终版 `verify`/diff 通过：只有目标子串变化，保护范围逐字节一致；轮次齐全且每轮 base 正确。
- `change_log.md` 覆盖所有轮次，含 base 版本与保护核验结果。
- 所有产物在 `/app/output/` 下；不能完成的项诚实写 partial 与原因，不编造。

## 失败与异常处理

- 目标找不到：记录搜索证据（试过的 id/标签/颜色/坐标），有相近候选报 `ambiguous`（只有指令无歧义点名才改），否则 `partial` 说明——**不猜着改**。
- SVG 解析错：只尝试修复目标区域；无法解析就报解析错误、`partial`，不输出坏图当 complete。
- 渲染工具缺失：PNG 预览可选，诚实跳过并标注，不伪造。
- 脚本报错/路径异常：读报错；脚本找不到时用第「运行环境与路径」的定位回退；仍不行就按脚本同款规则**手工只改目标子串**并记录原因，不要反复原样重试。
- 输入缺失：`partial` + 列出缺失路径 + 说明缺什么，不猜。

## result.json 参考形状（字段以 input output_contract 为准）

```json
{
  "case_id": "<真实 id>",
  "status": "complete",
  "modified_figure": "figure_edited.svg",
  "before_after": "before_after.md",
  "change_log": [
    {"round": 1, "base_version": "v00", "target": "markerA",
     "change": "fill #d62728 -> #ff7f0e", "protected_ok": true},
    {"round": 2, "base_version": "v01", "target": "markerB",
     "change": "replace with newMarkerB (kept original position/size)", "protected_ok": true}
  ]
}
```

`output_contract` 字段必须按输入逐字补全；上面只是示意，不代表固定字段。