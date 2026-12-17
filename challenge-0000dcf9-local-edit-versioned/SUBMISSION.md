# SUBMISSION.md — 科研绘图 G03「局部修改与连续版本保护」

## 好任务

本 Skill 面向科研插图的**对象级局部修改 + 连续版本保护**：给定一张 SVG 科研插图，
只把指定对象的颜色、材质或形状改掉，或把该对象替换为给定素材，其余内容（背景、坐标轴、
曲线、其他标记、图例等）保持原样；并且在连续多轮修改时，每轮都基于输入指定的底图版本，
完整继承此前已确认的修改结果。

- 典型输入：原图（SVG，必要时光栅）、目标对象/区域说明、具体修改说明、保护范围、
  需要使用的底图版本、必要时随附替换素材（统一由 `/input/case.json` + task.md 组织提供）。
- 期望产出：真实修改后的可编辑 SVG（+ 可选 PNG 预览）、修改前后对照、简明修改记录、
  以及含真实 `case_id` 且覆盖 `output_contract` 的 `result.json`。
- 明确不处理：成组文字与语言版本排版（归 G04）；不凭空创造/恢复原图不存在的实验细节。

为什么值得做：科研改图最常见的两类事故——「只想改一处却整图跟着变」和「多轮改动后选错底图、
把已确认的修改弄丢」——分别对应评审的前两个维度。把一个严谨的「结构化局部编辑 + 版本链」
步骤固化下来，正是这两类事故的解法，也是可复用到新案例的通用方法。

## 好作品

入口 `SKILL.md`（含 `name` / `description` frontmatter）给出完整操作步骤与判断规则；
配套资源分工如下：

- `scripts/run_case.py`：**一键驱动**（仅 stdlib）。读 `/input/case.json` → 重建版本链 → 逐轮用
  `svg_local_edit.py` 做字节级修改并 `verify` 保护 → 落 `/app/output/` 的修改图、前后对照、修改记录
  与尽力而为的 `result.json`；解析不了的结构诚实降级为 `MANUAL_NEEDED` 交给手工步骤。它把最易手误的
  「多命令串行跑」收敛成一条命令，仍保留人工兜底。
- `scripts/svg_local_edit.py`：字节级 SVG 局部编辑工具（仅 stdlib），提供
  `locate`（定位目标元素与字节跨度）/ `edit`（只改目标开标签内属性）/
  `replace`（用素材子树替换目标子树，中心可确定时自动平移保持原位置）/ `verify`（断言保护区字节不变、目标确有变化）/
  `render`（cairosvg 可选预览）。这是「保护范围」维度的工程保障：编辑按「目标子串」进行，
  未触及的字节原样保留，从机制上杜绝整图被重写。
- `references/svg-editing-guidelines.md`：SVG 目标定位顺序、颜色/材质/形状/替换四类修改
  与目标元素的对照表、保护范围核实方法。
- `references/output-schema.md`：`result.json` 契约模板（以输入 `output_contract` 为准，
  明确覆盖扁平映射与 JSON-Schema 两种形态）。

运行环境（官方 DeepSeek Harness）里工作目录是 `/app/work`、Skill 挂载在 `/app/submission`（同
`/skills/weekly-skill`），因此 `SKILL.md` 里脚本一律用**绝对路径** `"$SKILL_DIR/scripts/svg_local_edit.py"`
定位（先试 `/app/submission` 再回退 `/skills/weekly-skill`），避免相对路径找不到脚本；脚本定位执行前先
`ls` 确认脚本存在。输入固定读 `/input/case.json` + `/input/task.md`，产物统一落 `/app/output/`。

主要步骤：① 读取 `/input/case.json` 与全部图稿/素材，按输入重建版本链；② 精确定位目标
对象；③ 用脚本只改目标子串；④ `verify` 断言每个受保护 id 与底图字节一致；⑤ 渲染预览并
核对 diff 只落在目标；⑥ 每轮「复制指定底图版本 → 只应用本轮改动 → 产出新版本文件」严格
衔接；⑦ 落 `/app/output/` 的修改图、前后对照、修改记录与 `result.json`（平铺，不藏子目录）。

## 好效果

用**自备合成样例**真实验证（非平台评分，不编造基准分）：

- 样例 `G03-R02-01`：一张含 3 个数据标记、曲线、坐标轴、标题、图例的 SVG；
  第 1 轮把 `markerA` 颜色由 `#d62728` 改为 `#ff7f0e`，第 2 轮在 v01 基础上把 `markerB`
  圆点替换为紫色方形素材 `newMarkerB`。
- 结果：两轮各指定 12 个受保护元素，`verify` 均报告 `protected_bad: 0`；
  最终 v00→v02 的逐字节 diff 仅 2 行（markerA 颜色、markerB 子树），其余全部一致——
  「只改指定部分、其余保持原样、逐轮继承已确认修改」三点均成立。

补充：按官方运行环境（DeepSeek Harness，工作目录 `/app/work`、Skill 挂载 `/app/submission`/`/skills/weekly-skill`、
输入 `/input`、输出 `/app/output`）在本地搭了一个 1:1 目录仿真重放：① 旧版相对路径 `python3 scripts/...`
从 `/app/work` 触发 `FileNotFoundError`（脚本找不到）；② 改为**绝对路径定位**后全程跑通——第 1 轮改颜色、
第 2 轮素材替换，`verify` 报告 9/9 保护区字节不变，最终 diff 仅目标 2 行，`result.json` 可解析、`case_id`
真实、`output_contract` 字段无缺失、产物平铺在 `/app/output/`。该重放的完整日志见
`evidence/runtime-sim-*/`（本地合成样例，非平台评分）。
- v1.2.0 新增一键驱动 `run_case.py`，在本地对三类合成样例验证通过：① 扁平 `output_contract` 的
  两轮「改色 + 素材替换」；② **JSON-Schema 形态** `output_contract` + 不同字段名（`steps`/`object`/
  `change`/`keep`/`base:"previous"`）；③ `protect: "all-except-target"` 的整图 diff 校验。三者最终 diff
  均只落在目标元素（markerA 颜色、markerB 子树），保护范围逐字节一致，`result.json` 覆盖 contract
  全部必填字段。
- v1.3.0 的两处加固（本地实测）：① `replace` 当素材子树中心与目标中心不一致时自动用
  `<g transform="translate(dx,dy)">` 平移到目标中心（素材在原点也落对位置，中心确定不了才原样替换）；
  ② 支持一条修改带多个属性（`attrs`/`sets` 或单 `attr+value`），形状/材质类「移动+改尺寸」一次完成
  （实测 `markerC` 的 `cx/cy/r` 三项一次改对，`protected_ok=true`）。两处均无 MANUAL 降级、diff 只落目标。
- PNG 预览依赖 `cairosvg`，本地未安装时按文档诚实跳过（不伪造预览）。评测容器若无该库，
  预览项按「可选」处理。
- 已知限制：① SVG 元素若无 `id`/`data-label` 等稳定标识，需按颜色/坐标人工定位并记录理由，
  存在多义风险（已在 SKILL.md 明确要求遇到歧义上报 `partial`）；② 素材替换后原对象 id 消失，
  `verify` 的 target 检查需改为「旧 id 消失 + 新 id 出现」（SKILL.md 已写明该语义）；③
  光栅图修改依赖输入给出的 mask/坐标，缺失时不猜测、返回 partial。

以上均基于本地真实运行与逐字节核验，无未做检查编造。