# challenge-c6011c12 · 科研绘图｜系列图的素材与风格统一（G01）

- 入口 `SKILL.md`：系列 SVG 图稿的素材复用与视觉风格统一（对象/配色/字体/线型/术语），精确保留科学内容，产出可复用 `style_config.json` + `asset_map.json` + 合法 `result.json`。
- `scripts/unify.py`：确定性脚本（全局配色表 + 亮度分级安全改色 + 跨图对象/标注/身份键统一 + CSS 后代/继承/currentColor 有效样式 + 素材嵌入与实例 ID 隔离 + terms 整词边界/跨 tspan 保留样式 + output_contract 别名 + 可复用映射；PNG 预览先临时渲染再完整解码校验）。
- `scripts/fit_label.py`（可选）：字号放大后的简单横排标签用 Chromium 量测逐字框，必要时最小水平平移；空间不足时告警；无 Chromium 时优雅降级。
- `SUBMISSION.md`：任务选择、Skill 设计与实际验证说明（固定合成夹具上的自测与 11 项单机制独立复核）。
