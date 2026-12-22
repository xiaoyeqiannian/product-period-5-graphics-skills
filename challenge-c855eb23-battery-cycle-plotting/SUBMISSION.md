# SUBMISSION.md

## 好任务

本 Skill 面向「电池充放电与循环性能作图」中这类任务：给定一份电池测试记录
CSV 和一份作图配置 JSON，自动识别充/放电工步与有效循环、按活性物质量完成比容量
换算、严格按配置计算循环编号/容量保持率/容量类型/库仑效率，并生成电池性能图稿
（figure.svg）与平台统一约定的 result.json。

- 适用对象与场景：纽扣电池/软包电池等电化学循环测试数据（新威、Arbin、
  Biologic 等常见导出；列名中英文、mAh/Ah、mA/A、g/mg/kg 等变体）；论文、
  汇报中的电池循环性能图。
- 典型输入：电池测试记录 CSV（时间/电压/电流/容量/工步/循环等列）+ 作图配置
  JSON（活性物质量及单位、目标循环、保持率基准、容量类型、库仑效率定义、图宽）。
- 期望产出：figure.svg（电压-比容量充放电曲线 + 比容量-循环 + 库仑效率-循环）
  与 result.json（含 case_id、逐循环比容量/保持率/库仑效率、缺失数据标记）。
- 明确不处理：不读取私有二进制原始格式（.ndax/.raw/.res）；不凭空补造缺失的
  测量结果；不擅自更换配置指定的计算口径；不支持非电池（如超级电容/燃料电池）
  的专有工步定义。
- 为什么值得做：不同电池测试仪的列名、单位、容量计数方式差异极大，直接套用
  固定作图代码极易认错工步或算错比容量、保持率与库仑效率。一套覆盖常见变体、
  且把判定规则写清楚的 Skill，能让 AI 在新案例上一次跑对，而不是逐例返工。

## 好作品

入口 `SKILL.md` 是面向运行时 AI 的操作规程；脚本是规程的可执行形态，二者
共享同一套判定逻辑，避免"文档与代码不一致"。分工：

- `SKILL.md`：YAML frontmatter（name/description）+ 六段操作协议。核心是
  ① 工步识别（状态列 > 电流符号 > 电压斜率三级回退，CC/CV 细分）② 比容量换算
  （容量列 mAh/Ah 判定、单列累计/充电放电分列两种口径、质量单位 g/mg/kg 归一到
  克）③ 指标按配置计算（循环编号、保持率基准、容量类型、库仑效率定义全走配置，
  并特别处理"discharge 含 charge 子串"的中英文匹配陷阱）④ 缺失数据不补造、曲线
  断点如实呈现 ⑤ 图稿与 result.json 单一数据源。
- `scripts/plot_cycles.py`（附根目录同名入口 `plot_cycles.py`）：纯标准库实现，
  运行时约定按 `plot_cycles.py <数据.csv> <要求.json> <输出目录>` 调用，产出
  figure.svg + result.json。列名用别名表 + 括号单位剥离做模糊匹配，覆盖中英文
  常见变体；容量列自动判定单列累计/分列、mAh/Ah、是否比容量。脚本会**自动定位
  输入**（优先命令行参数，其次 `/input/case.json` 的 `files` 列表、递归 `/input/`
  查找 CSV/配置 JSON、或内联在 case.json 里的作图配置），输入缺失时降级为
  `status: partial` 并如实记录，绝不编造。
- `scripts/final_check.py`：无依赖 contract 校验器，把 `/input/case.json` 的
  `output_contract` 归一成 JSON Schema，校验 `result.case_id` 与 case 一致、全部
  必填字段存在且类型匹配（string/number/integer/boolean/array/object/null），
  退出码 0=pass / 1=fail / 2=文件缺失。
- `scripts/validate_result.py`：固定必填字段校验（无 contract 时的兜底）。
- `SUBMISSION.md`：本说明。`README.md`：调用方式与示例。

调用方式：`python3 plot_cycles.py <data.csv> <requirements.json> <output_dir>`。
新案例复用无需改脚本：解析器按列名/配置键的别名自动适配，未命中的变体会在
result.json 的 `missing_data` 里如实列出，便于定位。

## 好效果

我自备了三种代表性样例做本地验证（不涉及平台隐藏案例，也未编造任何基准分）：

1. 中文新威风格（单列"容量(mAh)"、累计含符号、恒流+恒压充电+恒流放电、
   8 mg 活性物质）：逐循环比容量/库仑效率/保持率与手算一致（如第 1 循环放电
   比容量 143.75 mAh/g，CE 95.04%）。
2. 英文 Arbin 风格（Charge_Capacity(Ah)/Discharge_Capacity(Ah) 分列、Ah 单位、
   质量 0.008 g）：第 1 循环放电比容量 143.75 mAh/g、CE 95.83%，与手算一致。
3. 无电流/无工步列（仅循环/电压/容量）：电压斜率回退识别充放电，放电比容量
   143.75 mAh/g、CE 95.83%，与手算一致。
4. output_contract 覆盖：用四种形态（JSON Schema / 扁平 `{字段:类型}` /
   `[{name,type,required}]` 行 / 字段名列表）的假 `case.json` 验证，脚本按契约
   注入必填字段，`scripts/final_check.py` 对 pass/fail/嵌套必填/类型不符/
   case_id 不匹配全部按预期判定（pass 或精准报错）。
5. 保持率基准缺失语义（2026-12-22 本地复测）：配置基准为不存在的 3/5 时，保留
   `retention_baseline_cycle` 为配置值、全部 `capacity_retention_pct` 为 null、
   `status=partial`，并在 `missing_data` 记录 `retention_baseline_missing`；
   基准存在（1/2）时数值与原来一致（如 [100, 83.3333]、[120, 100]），基准容量
   为零或缺失时保持 null 不补造。
6. 图稿与异常路径（2026-12-22 本地复测）：CE=131/140/150/负值均落在效率面板
   内（基线会把 >130 或负值裁到面板外）；`case_id` 为 `team/case-1`、`../escape`、
   `.`、`..`、符号链接、已存在同名文件等非常规值时不再崩溃，根目录 result.json
   与 figure.svg 正常生成、保留真实 case_id，并记录 `case_id_subdir_skipped`。

已知限制：① 工步的 CC/CV 边界依赖电流衰减幅度与电压平台，稀疏采样下可能把
CV 末段并入静置，导致充电容量小幅偏低（本地样例约 0.2%）；② 若 CSV 既无状态、
无电流又无电压斜率信息，识别会退回部分完成并如实标注，不猜测；③ 私有二进制
原始格式不在支持范围。上述情形都已在 result.json 的 `missing_data`/`status`
中显式记录，不产生静默错误结果。