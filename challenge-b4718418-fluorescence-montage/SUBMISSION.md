# SUBMISSION.md

## 好任务
本 Skill 面向「多通道荧光显微组图与比例尺」：把多个生物学样品的多个荧光通道（含 Merge 合成图）排成统一组图，逐格绘制按实际物理像素尺寸计算的准确比例尺，并输出 `figure.svg/pdf/png`、`figure_info.json`、`result.json`。

- 典型输入：`figure.json`（组图要求）+ 多页 16 位灰度 TIFF + 元数据（TIFF 内嵌 OME-XML 或同名 JSON，含物理像素尺寸、位深、通道名）。
- 期望产出：保留完整视野与原始纵横比的组图；同通道跨样品一致显示范围；符合统一规则的伪彩与 Merge；物理尺寸准确的比例尺；与实际图稿一致的 `figure_info.json`；满足 `output_contract` 的 `result.json`。
- 明确不做：细胞计数、图像分割、病理诊断等额外分析；不裁剪视野、不非等比拉伸；绝不用生图模型重绘或篡改显微结构；对缺失物理尺寸元数据的样品，如实标注并拒绝硬画比例尺。

这个任务之所以值得做：荧光定量比较完全依赖「同通道同亮度范围」与「比例尺真实长度」。通道顺序混、亮度范围各算各的、比例尺没按实际像素尺寸换算，都会让强度与结构大小的比较失去依据——这正是本题要纠正的科研绘图高频错误。

## 好作品
- 入口 `SKILL.md`：按 Harbor 沙箱真实契约写清运行步骤——输入 `/input`、输出 `/app/output`、cwd `/app/work`、Skill 可能在 `/skills/weekly-skill` 或 `/app/submission`；给出自动发现 `SKILL_DIR/INPUT_DIR` 的 shell 片段、一键运行命令、`final_check.py` 复核步骤与故障排查；全程**不需要 pip install**。同时写清 4 个评分维度对应的铁律（通道按名/物理换算、同通道统一显示范围与配色/Merge、比例尺按 X 轴像素尺寸、图稿与 figure_info 一致、原生分辨率、不裁剪/不重建）。
- `scripts/make_figure.py`（单文件、**纯 Python 标准库**，零第三方依赖）：按 `make_figure.py <输入目录> <输出目录>` 调用。
  - 自实现 TIFF 解析（多页、16 位，未压缩/Deflate/LZW/PackBits，Predictor=2，双端序，条带与平铺），不需要 tifffile/Pillow/numpy。
  - 自动发现输入：递归找 `figure.json`/`case.json`/TIFF；`case.json` 的 `files` 列表指向子目录时也会解析；传入目录缺失时回退检查 `/input`、`/app/input`。
  - 元数据：OME-XML、同名/侧车 JSON（`pixel_size_um/nm`、嵌套包裹、`BytesPerPixel` 等别名）、共享 `ome.xml` 多 `<Image>` 按名匹配；µm/nm/mm/m/cm/inch 换算；`px` 或无标定 → 比例尺 null 不编造。
  - 组图：通道按名对齐（防页序打乱）；具名通道清单限定展示/合并页；跨样品同通道统一显示范围；伪彩 figure.json > OME Color > 名兜底，颜色编码兼容 `#RRGGBB`/`#RGB`/`#RRGGBBAA`/`rgb()`/`rgba()`/`{r,g,b}`/颜色名/OME 十六进制与十进制整数；Merge `sum/max/mean/min/median`（兼容 `merge:"max"`、`merge_mode`、嵌套对象）。
  - 导出：原生分辨率 1:1 排版、混合尺寸行列对齐；SVG 嵌入 base64 PNG 面板 + 可编辑 `<text>` + 矢量 `<rect>` 比例尺；**PNG/PDF 用同一画布渲染，包含与 SVG 一致的标签、比例尺矩形与比例尺文字**（修复了旧版 PNG/PDF 只有裸面板、没有标注的问题）；PNG 自实现 zlib+CRC 与 pHYs(300 dpi)；PDF 自实现有效单页文件。
  - `result.json` 统一约定：启动即写可解析骨架；完成时顶层 `case_id`（来自 case.json，逐字节一致）、`status`、`produced_files`/`output_files`、`figure_info`、`limitations`、`notes`，并适配 `output_contract` 的数组、`{字段:类型}` 映射、JSON Schema `required/properties`、`{fields:[...]}` 形状，全部必填/声明字段在顶层以真实推导值 + 类型对齐填充；`additionalProperties:false` 时只保留声明字段避免被拒。
- `scripts/final_check.py`：纯标准库交付前校验（case_id 一致、`output_contract`、产物齐全）。根目录 `make_figure.py` 为同功能便捷入口。

## 好效果
（本地合成/真实感案例验证，见 README.md「本地验证」。）
- 自造 16 位多页 TIFF + 内嵌 OME-XML（`PhysicalSizeX=0.25 µm`、两通道 `DAPI`/`GFP`）+ `figure.json`（双样品、DAPI+GFP+Merge、比例尺 10 µm）跑通：`figure.svg` 可解析，显微图为 base64 位图、标签/比例尺文字为 `<text>`、比例尺为矢量 `<rect>`；`figure.png` 300 dpi 且为含标签和比例尺的完整版面；`figure.pdf` 有效且与 PNG 同画布；`figure_info.json` 中同通道显示范围唯一、`scale_bar_px = 10 µm ÷ 0.25 µm/px = 40 px` 记录与绘制一致。
- 边界回归 23 类全绿：通道打乱按名对齐、nm 单位、无单位 µm 惯例、`px` 无标定留空、无元数据留空、共享 ome.xml 多 Image、OME Color 优先、颜色编码 4 类变体、Merge 模式、`channels` 字典、混合尺寸原生排版、比例尺样式按面板落地、各向异性 X/Y、位深显式覆盖、case.json case_id 权威、无 figure.json 回退、契约自适应 + final_check pass、final_check 负例拒绝。
- 本地真实感评分器（`scorers/fluo_realistic.py`，10 个固定案例）候选 100 分，naive 基线 77.39，增益 22.61——**这是本地测量口径，不是官方 Harbor 分**；本提交的正式成绩以平台 `scoreIsFinal=true` 为准，不填充未测分数。
- 已知限制：只解析灰度 TIFF（不做 RGB 多通道拆分）；不支持浮点像素；PNG/PDF 标签用内置 5×7 位图字体（SVG 为可编辑文本）；无物理标定时不画比例尺。前四次正式提交 0 分的原因未获官方日志确认，本版针对已定位的运行时依赖、路径契约、PNG/PDF 标注缺失、result.json 契约形状不全等具体缺陷做了加固与修复。
