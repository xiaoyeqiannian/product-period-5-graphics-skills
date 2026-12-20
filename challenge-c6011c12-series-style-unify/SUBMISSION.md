# SUBMISSION.md

## 好任务

本 Skill 面向「系列图的素材与风格统一」中的**科研 SVG 系列图**统一任务：

- **适用对象与场景**：一篇论文/一套汇报里成组出现的科研插画（示意图、流程/机制图、图板），由多张可编辑 SVG 组成，且已给定一份 `style.json`（确认配色/字体/线型）与可选素材（`assets_map.json` + 素材 SVG、`terms.csv`）。典型输入是「若干张风格不一致的系列 SVG + 一份确认样式规则」，期望产出「视觉统一、可编辑、素材复用、可继续沿用」的整套图稿 + 可复用样式配置 + 素材映射 + 合法 `result.json`。
- **明确不处理**：不负责从零创造科学内容、不负责像素级位图重绘、不做“顶刊审美”或“去 AI 味”评判；对缺失输入、无法确定语义的样式规则保持原样并如实标注，而不是猜测补造。
- **为什么值得做**：多数科研图失败在“各图各改、换一张就要重新调一遍”。本 Skill 把“统一”变成一套确定、可复核、可复用（新增/替换图稿直接沿用）的流程，直接同时服务“风格一致、内容精确保留、素材关系可复用”三项评分要求。

## 好作品

- **入口 `SKILL.md`**：含有效 frontmatter；内置“铁律 → 读契约 → 读样式/素材/术语 → 统一 → 素材复用复核 → 复核 → 渲染 → 补 result.json → 自检”的完整步骤，并逐条给出判断规则与失败处理。
- **`scripts/unify.py`**（纯标准库、无第三方依赖）：确定性执行核心，六项保证：
  1. **只改样式属性**（fill/stroke/stroke-width/font-family/stop-color），几何、文本、结构、节点数原样保留；
  2. **全局配色表**——所有图稿共用同一张 old→new 映射，同一源颜色在所有图里得到同一目标色；
  3. **亮度分级 + 近灰判定保险**——背景↔背景、墨色文字/线条/深灰描边↔墨色、数据色↔数据色，绝不把图注文字或中性描边灰改成数据色或背景色；
  4. **跨图标注统一（对象 + 文本）**——按「`<text>` 标注 → 其前最近的叶子形状」建立对象对应，把同名标注在图间不一致的样式归一到同一值，覆盖形状 `fill`、形状 `stroke`（描边色）、文本 `font-size`（字号）、文本 `font-family`/`fill`（字体/文本色）四类；直接修“同一对象在 A 图红、B 图紫”“描边 A 图深灰、B 图中灰”“同一标注字号 12 vs 16”这类跨图裂口（颜色优先 `object_styles` → 确认调色板已有色 → 多数色，字号/字体按多数值）；
  5. **素材确定性嵌入**——按 id/aria-label/data-name/class 或同名 `<text>` 标注定位目标对象，用素材 SVG 图形替换原画法（`<g transform>` 保留原位置原尺寸），定位不到则如实记 `unlocated`、绝不硬塞；
  6. **直接产出合法 `result.json`**——含真实 case_id + 尽量覆盖 output_contract 的全部字段 + 诚实 status/sources/limitations。
  脚本同时负责：从 `style.json` 自动抽取并归一化样式（含「对象名→颜色」自动发现）、`terms.csv` 文本替换、尽力渲染 PNG、产出可复用 `style_config.json` 与 `asset_map.json`（含 embed_log）。
- **分工与判断规则**：语义判断（style.json 各 key 的真实含义、对象↔素材怎么对应）由 Agent 在 Step 1/2/3.5 完成；机械的确定性改写（改色/统一字体/术语/素材嵌入/result.json）由脚本完成；Step 4 是强制复核闸门（发现映射错误就改 `style_config.json` 的 `color_map`/`object_styles` 后 `--spec` 重跑）。
- **如何复用**：换一张/新增图稿，用已固化的 `style_config.json` + `asset_map.json` 对新手稿执行 `python3 scripts/unify.py ... --spec style_config.json` 即可沿用同一套规则。

## 好效果

用自备样例（合成 SVG fixture，覆盖 5 个案例变体 01-01~01-05：2 图/3 图/带素材/带术语/跨图描边与字号文本色不一致）实际回放验证，112/112 项断言全绿（其中 01-05 的 6 项跨图「描边/字号/文本色」统一断言在旧版上会 FAIL，本版修复后全 PASS），结论如下：

1. **跨图配色统一（含异色同对象 + 描边 + 文本色）**：两图里同一对象「Sample Tube」分别用红与紫，经脚本后统一到同一色；同对象「Cell Incubator」（绿 vs 蓝）同样归一到同一色；对象描边「深灰 #333333 vs 中灰 #555555」统一到同一描边色；文本颜色「#000000 vs #111111」统一到同一文本色；文字、背景、中性描边不会被误改。
2. **字体/线型统一（含字号）**：多图 `font-family` 统一为 style.json 指定的 Arial、同一标注的字号（12 vs 16）统一到同一值、`stroke-width`/`stroke-dasharray` 统一；`<text>` 内容与几何路径/坐标零改动（几何 bounds 一致）。
3. **素材复用**：`assets_map.json` 指定 sample_tube/incubator 后，脚本把对应对象画法替换为素材 SVG 图形（`<g transform>` 保留原位置原尺寸），4 处嵌入全部 `embedded`，对象数量与其余内容不变；plate_reader 等未映射素材保留在清单、不误改。
4. **可复用产物**：每张图产出统一 SVG，同时产出 `style_config.json`（palette/font/line/color_map/object_styles）与 `asset_map.json`（含 asset→figure→对象/位置 embed_log）用于新增/替换图稿直接沿用；`result.json` 含真实 case_id + output_contract 字段。
5. **内容保留**：对象数量、`<text>` 原文（除 terms.csv 指定替换外）、`path d`、坐标、`viewBox` 逐项核对与原图一致（只变样式）。

**已知限制**：① 本地环境无 SVG 栅格化器（无 cairosvg/rsvg/Inkscape/浏览器），PNG 预览由运行环境中的渲染工具（browser-automation / office-renderer / cairosvg）补齐，脚本已做“尽力渲染、失败如实标注”的降级；② 素材嵌入依赖「id/aria-label/data-name/class/同名 text 标注」能定位目标对象，定位不到时如实记 unlocated、不破坏内容，由 Agent 在 Step 3.5 用手工编辑补救；③ style.json 若采用完全陌生的字段命名，自动抽取需经 Step 4 复核修正；④ 语义最难的“无标注、无 id 的形状级对象对应”仍需 Agent 判断，脚本不做破坏性猜测。