# 荧光显微组图与比例尺（challenge-b4718418）

可复用 Skill：指导 AI 把多通道荧光显微 TIFF 组成统一版面并绘制物理校准比例尺。入口 `SKILL.md`，运行时脚本 `scripts/make_figure.py <输入目录> <输出目录>`。

- 输出：`figure.svg`（位图面板 + 可编辑文本标签 + 矢量比例尺）、`figure.pdf`（同版面，含标签与比例尺）、`figure.png`（300 dpi，含标签与比例尺）、`figure_info.json`、`result.json`。
- 依赖：**纯 Python 3 标准库**（不需要 numpy / Pillow / tifffile，不需要 `pip install`）。
- 运行时契约：Harbor 沙箱内输入在 `/input`，输出写 `/app/output`，工作目录 `/app/work`，Skill 在 `/skills/weekly-skill` 或 `/app/submission`；脚本与 `SKILL.md` 都按此约定给出绝对路径与自动发现逻辑。

## 快速运行（Harbor 沙箱）
```bash
SKILL_MD=$(ls /skills/weekly-skill/SKILL.md /app/submission/SKILL.md 2>/dev/null | head -1)
SKILL_DIR=$(dirname "$SKILL_MD")
mkdir -p /app/output /app/work
python3 "$SKILL_DIR/scripts/make_figure.py" /input /app/output
python3 "$SKILL_DIR/scripts/final_check.py" --case /input/case.json --result /app/output/result.json --output-root /app/output
```

本地或其他目录：`python3 scripts/make_figure.py <输入目录> <输出目录>`；根目录 `make_figure.py` 是同功能便捷入口。

## 脚本分工
- `scripts/make_figure.py <in> <out>`：纯标准库实现。
  - **纯 Python TIFF 解析**：多页、8/16/32 位灰度，小端/大端，未压缩 / Deflate(zlib) / LZW / PackBits，Predictor=2，条带与平铺；按 IFD 读取 `ImageDescription`。
  - **元数据**：TIFF 内嵌 OME-XML、同名侧车 JSON（`x.json`/`x.ome.json`，支持 `pixel_size_um/nm`、嵌套包裹、`BytesPerPixel` 等别名）、共享 `ome.xml`（多 `<Image>` 按名匹配）；单位换算 µm/nm/mm/m/cm/inch；`px` 或不含物理标定 → 比例尺留空不编造。
  - **通道与配色**：按通道名对齐（防页序打乱）；具名清单限定展示/合并的通道；跨样品同通道统一显示范围；伪彩优先级 figure.json > OME Channel Color > 染料名兜底；颜色编码兼容 `#RRGGBB`/`#RGB`/`#RRGGBBAA`/`rgb()/rgba()`/`{r,g,b}`/颜色名/OME 十六进制或十进制整数。
  - **Merge**：`sum/max/mean/min/median`，兼容 `merge: "max"`、`merge_mode`、嵌套 `merge:{enabled,mode}`；`merge:false` 不输出 Merge。
  - **比例尺**：严格按 X 轴物理像素尺寸计算 `bar_px = bar_um / um_per_px_x`；记录与 SVG/PNG/PDF 绘制使用同一整数像素值；每样品可覆盖颜色/粗细/位置/文字；无标定时为 null 且不画。
  - **版面与导出**：原生分辨率 1:1 排版（不裁剪、不拉伸），混合尺寸按行列最大值对齐；SVG 嵌入 base64 PNG 面板、`<text>` 可编辑标签、矢量 `<rect>` 比例尺；PNG 自实现 zlib+CRC 编码并写 pHYs(300 dpi)；PDF 自实现最小有效单页 PDF。**PNG/PDF 渲染与 SVG 一致的完整版面（含标签、比例尺矩形与文字）**。
  - **result.json**：启动先写可解析骨架；完成时顶层写 `case_id`、`status`、`produced_files`/`output_files`、`figure_info`、`limitations`、`notes`，并适配 `output_contract` 全部常见形状（字段数组、`{字段: 类型}` 映射、JSON Schema `required/properties`、`{fields:[...]}`），按声明类型做真实推导与别名解析；严格闭集契约只保留 `case_id` + 契约字段。
- `scripts/final_check.py`：纯标准库交付前校验（case_id 一致、`output_contract` JSON Schema 子集、产物文件存在）。根目录 `make_figure.py` 为便捷入口。

## 本地验证
本地合成/真实感案例（16 位多页 TIFF + 内嵌 OME-XML 0.25/0.40 µm 两样品 + figure.json，含 nm 单位、侧车 JSON、共享 ome.xml、通道打乱等变体）：
- `tests/test_channel_and_units.py` 6/6、`tests/test_edge_cases.py` 4/4、`tests/test_figure_variants.py` 8/8、`tests/test_round5_variants.py` 5/5 全绿（23 类边界）。
- `scorers/fluo_realistic.py` 在 10 个固定真实感案例上本地得分 100（naive 基线 77.39，增益 22.61）——这是本地测量口径，**不是官方 Harbor 分**。
- 另外做了纯标准库运行验证（无 site-packages 的 `python3 -S`）与模拟 Harbor 目录布局（输入目录 / 输出目录 / 非 Skill cwd）验证，脚本无需任何第三方包。

## 适用限制
不裁剪/非等比缩放；不做计数/分割/诊断；缺物理尺寸元数据时保持 null 并拒绝硬画比例尺；只解析灰度 TIFF（不支持 RGB 多通道 TIFF 的通道分离）；不支持浮点像素；PNG/PDF 的标签文字使用内置 5×7 位图字体（SVG 中为可编辑矢量文本）。
