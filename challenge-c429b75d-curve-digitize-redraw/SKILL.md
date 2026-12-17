---
name: curve-digitize-redraw
description: 从二维科研曲线图片（PNG/JPG 折线图或竖棒图）中恢复可辨认的系列数据，并重绘成可编辑的矢量图。结合配套 meta.json 完成横/纵坐标像素标定（线性轴、对数轴、按坐标框高度比例表示纵轴）、按颜色区分系列、提取折线/竖棒数据，产出 data.csv（表头 series,x,y）、可编辑 figure.svg（真实 text + 矢量图元）与 result.json。When the task supplies a curve/bar plot image plus a meta.json of axis ticks/type/labels and series name/color/chart-type and asks to recover the data and redraw an editable vector figure, use this skill.
---

# 曲线图片的数据恢复与可编辑重绘

把一张只剩 PNG/JPG 的折线图或竖棒图，恢复成三条可复核的产物：
`data.csv`（系列数据表）、`figure.svg`（可编辑矢量重绘）、`result.json`（结构化结果）。
恢复结果是对图片视觉内容的**估读**，不是找回已丢失的原始测量记录——如实标注不确定，不补造数据。

## 按实际输入选择入口

题面只保证图片和 meta.json。仅有这两项时，直接运行 `python3 digitize.py <图片> <meta.json> <输出目录>`，在指定目录核对 CSV、SVG 和 JSON。下文所有 case.json、case_id、output_contract、父目录镜像和 Harbor 路径要求仅适用于实际提供了该契约的任务。缺少契约时不要等待额外文件或编造标识。

纯柱图自动标定时，脚本用柱心匹配最近的框下刻度。至少三组且不少于半数的组须包含全部系列，同组同系列最多一根柱。完整组最左和最右柱心的中点与刻度相差不超过两像素，各系列相对刻度的偏移与其中位数相差不超过两像素，线性拟合残差不超过一像素。符合时按刻度值反算框范围。若任务明确指定框端点，使用 `--box x0,y0,x1,y1` 固定实测框，沿用给定范围。检查 SVG 标签与柱组对应关系，并核实 result.json 的状态与非空 CSV，退出码不能单独证明恢复成功。

## 铁律（优先级最高）
1. **先读契约再动手**：先读 `/input/case.json`（若存在）拿到 `case_id` 与 `output_contract` 的全部字段；再读 `task.md` 补要求。一切判断基于实际读到的文件，不脑补。
2. **只恢复可见内容**：折线/竖棒按「系列分别提取」，绝不把整张 PNG/JPG 位图渲进 SVG（禁止 `<image>`/base64 冒充矢量重绘）。
3. **数据如实**：不造数据、不用 0 填缺口、不把推断当原文；办不到就写 `partial` 并说明原因。
4. **可编辑**：figure.svg 的全部文字必须是 `<text>`，曲线/竖棒必须是 `<polyline>`/`<rect>`/`<path>` 真实矢量图元。
5. **元数据优先**：坐标轴名称、轴类型、刻度、系列颜色与图例一律以 meta.json 为准；meta.json 没给的才从图片自动推断，并在 result 里注明来源。

## 输入（先全部定位）
- `/input/case.json` —— **唯一事实源**：真实 `case_id`、`files`（图像/meta 的实际路径）、`output_contract`（result.json 必填字段名与类型，逐字段读全）。
- `/input/task.md` —— 任务说明（可能有额外产出要求）。
- 曲线图片：PNG 或 JPG（折线图/竖棒图），路径以 `case.json` 的 `files` 为准（通常在 `/input/inputs/` 下）。
- `meta.json`：坐标刻度、轴类型（线性/对数/高度比）、轴名称、各系列的 name/color/图表类型（line/bar）。

定位输入材料：**优先按 `case.json` 的 `files` 定位**图像与 meta.json；若 `files` 缺失，再 `ls -R /input` 找到唯一的 PNG/JPG 与 meta.json。案例的 `case_id` 与 `output_contract` 一律以 `/input/case.json` 为准，不从 meta.json 猜。

## 输出（全 UTF-8；Harbor 读取约定：最终产物在 `/app/output/<case_id>/`，合并 `result.json` 在 `/app/output/result.json`）
- `data.csv` —— 表头固定 `series,x,y`，每行一个恢复点，series 用 meta 里的系列名。同名时首项保留原名，后续按输入顺序追加 [2]、[3] 等编号，跳过已占用名称。SVG 图例保留原文，按颜色对照 result.json。
- `figure.svg` —— 可编辑重绘：轴框、刻度与标签（`<text>`）、轴名称、曲线 `<polyline>`/竖棒 `<rect>`、图例（色块+`<text>`）。
- `result.json` —— 含真实 `case_id` + `output_contract` 声明的**全部**字段（字段名/类型逐字照抄，值取自真实产物）+ 诚实状态/来源/限制；同一内容同时落到 `/app/output/<case_id>/result.json` 与 `/app/output/result.json`（平台从后者读 `case_id` + `output_contract`）。

## 步骤

### Step 0 · 读契约
读 `/input/case.json`：记下 `case_id` 与 `output_contract` 每个字段（字段名、类型、期望取值与相对路径）。读 `/input/task.md` 补要求。
**result.json 最终必须覆盖 output_contract 的全部字段**，不得漏、不得改名。`case_id` 直接从输入复制，禁止 `runtime-assigned`/`EXAMPLE-*` 之类占位。

### Step 1 · 定位并检查 meta.json
打开 meta.json，确认它包含：轴类型（log/linear/ratio）、轴范围（或刻度）、轴名称、系列（name/color/type）。
脚本内置了多套常见字段别名与防御解析；如果脚本对某个字段解析不到（你在 result 里看到缺失），按下面 Step 2.5 用 `--meta-canonical` 给出规整后的元数据。

### Step 2 · 运行 digitize.py（确定性脚本）
脚本随本 Skill 一起发布，运行时（Harbor 约定）位于 `/app/submission/digitize.py`；
若不在，就 `find / -name digitize.py 2>/dev/null` 定位（Skill 包被解到 `/app/submission/` 时就在该目录）。用**真实 case_id** 作输出子目录，并把 `/input/case.json` 作为契约源传入：

```bash
python3 /app/submission/digitize.py <图片> <meta.json> /app/output/<case_id> \
  --case /input/case.json
```

脚本会写 `/app/output/<case_id>/data.csv|figure.svg|result.json`，并（仅当 `--case` 的顶层字符串 `case_id` 与 `/app/output/` 下的直接子目录名一致且路径不含符号链接时）自动把合并 result.json 镜像到 `/app/output/result.json`。工作中间过程放 `/app/work`。脚本完成：
1. 从 meta.json 归一并解析轴与系列（case_id / chart_type / x_axis / y_axis / series）。
2. 对数横轴须设 x_axis.type 为 log 并提供正数范围。竖棒按像素中心取 x。纯柱图未指定 --box 时，脚本会用柱组中心核对外伸主刻度，在对数空间拟合横轴。若主次刻度等长或柱组不对齐，请核对元数据中的完整轴范围。检测坐标框（图像轴框的像素位置），做像素→数值标定（横轴线性或对数；纵轴线性/对数/高度比）。
3. 按系列颜色把框内像素分到各系列（邻近色 + 去网格线/坐标轴反走样 + 去图例色块的几何过滤）。
4. 折线：逐列取中位 y 得到折线点；竖棒按独立色块的横纵截面中位数估计四边，CSV 记录中心横坐标与棒顶值，SVG 保留可见底边与宽度。系列 type 或 chart_type 优先于整图类型。请检查同色图例是否误收、相接竖棒是否合并。
5. 写 `data.csv`（`series,x,y`）、`figure.svg`（按 meta 的轴范围/刻度/名称/颜色/图例重绘）、`result.json`（骨架）。

成功打印类似 `digitize: N series, M points; box=(x0,y0,x1,y1)`。

### Step 2.5 · meta.json 结构特殊时的接管
如果你读过 meta.json 后发现语义字段名脚本不认识（比如轴范围写在很偏的键里），
把它规整成一个规范字典写到 `/app/work/meta_canonical.json`：

```json
{
  "case_id": "<原样>",
  "chart_type": "line|bar",
  "x_axis": {"label":"…","type":"linear","min":0,"max":10,"ticks":[0,2,4,6,8,10]},
  "y_axis": {"label":"…","type":"linear|log|ratio","min":0,"max":100,"ticks":[…]},
  "series": [{"name":"…","color":"#rrggbb","type":"line|bar"}, …]
}
```

再重跑：
```bash
python3 /app/submission/digitize.py <图片> <meta.json> /app/output/<case_id> \
  --case /input/case.json --meta-canonical /app/work/meta_canonical.json
```
若坐标框检测偏了，可用 `--box "x0,y0,x1,y1"`（像素，y0=顶）覆盖。

### Step 3 · 复核数据（不能跳过）
- `data.csv` 首行必须是 `series,x,y`；每个 series 名与 meta 一致或符合上述同名编号规则；点数量>0 且随 x 单调、形状与图中曲线/竖棒相符。
- 图里有明显系列却被漏掉：回 Step 2.5 检查该系列 color/type 是否解析正确。
- 抽查 3~5 个点：手算 `y = ymin + (ymax-ymin)*(ybottom - py)/(ybottom - ytop)`（线性轴）核对数量级；对数轴用 log 插值核对。

### Step 4 · 复核 SVG 可编辑性（不能跳过）
读 `figure.svg` 确认：
- 无 `<image>`、无 base64（不嵌入位图）。
- 轴名/刻度/图例文字都是 `<text>`；曲线是 `<polyline>`/`<path>`、竖棒是 `<rect>`。
- 轴范围/刻度/轴名颜色与 meta 一致。

### Step 5 · 写 result.json（覆盖 output_contract 全部字段）
脚本已在 `/app/output/<case_id>/result.json` 与 `/app/output/result.json` 生成结果，并已把 `output_contract` 的每个字段按字段名/类型映射真实值写到 result.json **顶层**（如 `data.csv`/`figure.svg` 的相对路径、系列数/点数、系列名数组、轴对象、status、boolean；`file:` 描述式字段取其后文件名）。你复核并只补齐脚本没映射对/漏掉的字段：
- `case_id`：与 `/input/case.json` 逐字节一致。
- `output_contract` 声明的**全部**字段：字段名/类型逐字照抄，值取自真实产物——如要求 `data.csv`/`figure.svg` 的路径，就写相对 `/app/output/<case_id>/` 的真实文件名/相对路径；要求数量/状态就写真实数字/`complete|partial`。不存在的路径不得写入；陌生字段给诚实的结构化值（字符串/数组/对象按 `output_contract` 类型），不要漏。
- 对照 meta 逐系列核查 CSV。若任一系列没有数据，检查颜色、图型和绘图区后重跑。仍无可辨数据时保留零点明细，在 limitations 列出缺失名，状态写 partial，恢复数只计有数据的系列。不要补造点。
- 附加诚实字段：`status`（`complete|partial`）、`series`（每系列 name/color/点数）、`recovered`（系列数、总点数）、`plot_box_px`、`produced_files`、`limitations`（未能完成/不确定处）、`axis`（轴类型与范围）。
- **不编造**「已渲染」「已验证兼容性」等未发生的事。

### Step 6 · 收尾自检
- `result.json` 可被 `json.load` 解析；`case_id` 非占位符（不能是 `runtime-assigned` 之类）。
- `/app/output/result.json` 与 `/app/output/<case_id>/result.json` 内容一致，且覆盖 `output_contract` 全部字段；三个产物都在 `/app/output/<case_id>/`。
- 部分完成时写明「哪部分完成、哪部分缺失、为何」。
- 禁止：把 PNG/JPG 直接嵌进 SVG；把 `data.csv` 表头写成别的；虚构坐标或数据。

## 失败与异常处理
- **找不到图/meta**：如实记录缺失项，`status: input_error` 并写清缺哪个，继续能做的部分。
- **脚本报错**：读报错 → 若是 meta 结构特殊，走 Step 2.5；若是图太脏（严重水印/极低分辨率），先写 partial + 限制说明，不要反复原样重试。
- **某系列颜色太淡（接近白）或与网格线同色**：如实标注该系列可能缺失/不完整，不硬凑。
- **对数轴下限 ≤0**：脚本已夹到 >0；在 result 标注插值时使用的下限假设。

同色的一组竖棒与一条折线按竖向连续像素和矩形填充率分离。检查宽矮柱、短于 6 像素的棒、陡线和交叉区域，斜向遮挡处可能缺点。无法区分时在限制中注明。

## 换一张图 / 复用
拿到新图 + 新 meta.json 后，直接重跑
`python3 /app/submission/digitize.py <新图片> <新meta.json> /app/output/<case_id> --case /input/case.json`，
脚本会重新标定、分系列、提取并重绘；无需改代码。

## 同色混合图复核
同一颜色恰有一条折线和一个竖棒系列时，明确标出各自类型。脚本先识别实心高棒，再用共同底边寻找孤立矮棒。核对原图中的柱顶、短横线和交叉处。斜线穿过宽棒、浮动矮棒或贴底短线可能无法分清，请在结果说明中注明不确定区域。

普通目录只在指定目录内写三件套。可用 `--merged-result <路径>` 另存 JSON。失败时检查 status，旧数据会替换为表头、错误图和错误报告。
