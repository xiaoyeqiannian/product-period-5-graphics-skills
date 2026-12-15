# SVG 局部编辑参考（结构与保护范围）

## 为什么用「结构化文本编辑」而不是重渲染

评分维度「不该改的地方是否保持原样」要求保护范围内的非目标对象、背景、未要求改动的内容保持不变。
重渲染/重新导出 SVG 会重排属性顺序、重写缩进、规范化颜色，导致全文件 diff、保护区被污染。
因此：**只改目标元素所在的子串，其余字节原样保留**。`scripts/svg_local_edit.py` 已实现这一点。

## 常见 SVG 修改与目标元素

| 修改意图 | 目标元素 | 编辑的属性 |
|---|---|---|
| 换颜色 | `circle/rect/path/polygon/...` | `fill`、`stroke` |
| 换材质 | 目标元素 + 其 `fill="url(#id)"` 引用的 `linearGradient`/`radialGradient`/`pattern` | `stop-color`、`stop-opacity`、`fill-opacity`、`filter` |
| 换形状 | 目标元素 | `d`（path）、`points`（polygon/polyline）、`cx/cy/r`（circle）、`width/height`（rect） |
| 替换素材 | 目标整棵子树 | 用 `replace` 子命令整体替换为素材 SVG 的某棵子树 |

## 目标定位顺序

1. `case.json` 直接给的 object id / region id。
2. SVG 元素上的 `id` / `data-label` / `inkscape:label` / `label` / `name`。
3. 若只给自然语言描述（如「右上角的红色标记」），先在 SVG 里定位颜色 `#d62728` / 坐标右上角的元素，把**选择理由**写进 run_log 与 change_log。
4. 找不到就 `status: partial`，不要乱改一个「看起来像」的元素。

## 保护范围核实

- 保护范围可能以 id 列表、区域坐标、或「除目标外全部」给出。
- 用 `verify` 子命令断言每个受保护 id 的字节串与 base 完全一致。
- 「除目标外全部」的情况：直接 diff base 与 edited，确认差异只落在目标 id 的子串内。
- 若 `verify ... --protect` 报 `protected_bad > 0`，撤销重做，不要带着保护污染交付。

## 多轮版本衔接

- 每轮 =「复制指定 base 版本文件 → 只应用本轮这一个 edit → 产出新版本文件」。
- 绝不「改原图再手工重放前几轮」，那样必然丢修改或改错底图。
- 版本文件命名确定性递增：`versions/v01.svg`、`v02.svg`…，registry 记录 `base_version -> version_id` 的边。
- 输入若指定底图版本 id，先到 registry / 输入版本目录取回那一版，再在其上改。