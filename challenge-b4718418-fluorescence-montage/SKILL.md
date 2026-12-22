---
name: fluorescence-microscopy-montage
description: Build publication-ready multi-channel fluorescence microscopy montage figures (figure.svg, figure.pdf, figure.png at 300 dpi, figure_info.json, result.json) with physically calibrated scale bars from 8/16-bit single- or multi-page TIFFs plus OME-XML, sidecar JSON or shared ome.xml metadata. Pure Python standard library, no numpy/Pillow/tifffile needed. Use for fluorescence microscopy panel composition, channel pseudo-coloring, Merge panels, and scale-bar calibration tasks where figure.json specifies samples/channels/scalebar and case.json specifies output_contract.
---

# 荧光显微组图与比例尺（Fluorescence Microscopy Montage）

把多个样品、多个荧光通道（以及 Merge 合成图）按统一规则排成组图，逐格绘制按**实际物理像素尺寸**换算的比例尺，并输出图稿与可核对的信息记录。

本 Skill 的脚本是**纯 Python 标准库**实现：不需要 `pip install`，不需要 numpy / Pillow / tifffile。16 位多页 TIFF 由标准库直接解析。

## 1. 先定位输入、输出与 Skill 目录（Harbor 沙箱契约）

Harbor 运行时通常如下（以实际看到的目录为准）：

| 内容 | 典型路径 |
|---|---|
| 输入 | `/input`（`/input/case.json`、`/input/figure.json`、`/input/*.tif` 或 `/input/inputs/...`） |
| 输出 | `/app/output`（只写 `/app/output` 与 `/app/work`） |
| 工作目录 | `/app/work`（cwd，**不是** Skill 目录） |
| Skill | `/skills/weekly-skill` 或 `/app/submission`（含 `SKILL.md` 与 `scripts/`） |

先执行下面一小段，确定 `SKILL_DIR` 与 `INPUT_DIR`，不要假设 cwd 就是 Skill 目录：

```bash
SKILL_MD=$(ls /skills/weekly-skill/SKILL.md /app/submission/SKILL.md "$(dirname "$PWD")/SKILL.md" 2>/dev/null | head -1)
if [ -z "$SKILL_MD" ]; then
  SKILL_MD=$(find /skills /app -maxdepth 4 -name SKILL.md 2>/dev/null | head -1)
fi
SKILL_DIR=$(dirname "$SKILL_MD")
echo "SKILL_DIR=$SKILL_DIR"
if [ -d /input ]; then INPUT_DIR=/input; elif [ -d /app/input ]; then INPUT_DIR=/app/input; else INPUT_DIR=$(find / -maxdepth 3 -name case.json 2>/dev/null | head -1 | xargs -r dirname); fi
echo "INPUT_DIR=$INPUT_DIR"
ls -la "$INPUT_DIR"
```

## 2. 一键运行（不要 pip install）

```bash
mkdir -p /app/output /app/work
python3 "$SKILL_DIR/scripts/make_figure.py" "$INPUT_DIR" /app/output
```

- 调用约定：`make_figure.py <输入目录> <输出目录>`。脚本自己会递归查找 `figure.json`、`case.json` 与全部 `.tif/.tiff`，并从 `case.json` 的 `files/inputs` 列表解析外部路径；即使把目录换成 `/input` 也能运行。
- 若 shell 找不到脚本，直接使用绝对路径，例如 `python3 /skills/weekly-skill/scripts/make_figure.py /input /app/output`。
- 若 `python3` 不可用，依次尝试 `python3.11`、`python3.10`、`python3`；不需要任何第三方包。
- 脚本退出码 0 表示已产出五件套；若输入确实缺失 TIFF，会写出 `status=input_error` 的 `result.json`（不崩溃）。

## 3. 交付前复核（必须做）

```bash
python3 "$SKILL_DIR/scripts/final_check.py" \
  --case "$INPUT_DIR/case.json" \
  --result /app/output/result.json \
  --output-root /app/output
```

`final_check.py` 是纯标准库校验器，输出 JSON 报告：

- `status: pass` 才算通过；`review`/`fail` 时按 `errors` 修正。
- 必查：`result.json` 的 `case_id` 与 `case.json` 完全一致（**禁止占位符**，如 `runtime-assigned`）；`output_contract` 要求的所有字段都在 `result.json` **顶层**；`figure.svg/figure.pdf/figure.png/figure_info.json/result.json` 真实存在且非空。
- 若 `final_check.py` 报缺字段：先看 `/app/output/figure_info.json` 里是否已有对应真实数值，再把它补到 `result.json` 顶层（字段名按契约原文，不要改名），重跑校验直到 pass。
- 若契约是 `{"字段": "类型"}` 映射或字符串数组，脚本也会自动补齐；但运行后仍要复核一次。

## 4. 输入与判定规则（脚本已实现，人工复核时对照）

### 4.1 组图配置 `figure.json`

兼容常见结构：顶层或 `figure/montage/layout/data/plot/config/spec` 包裹下的 `samples` / `panels` / `images`（支持列表或 `{名称: 文件}` 字典）；每个样品支持 `file`（或 `filename/path/image/tif`）、`channels`（字符串列表、对象列表、或 `{通道名: 颜色/配置}` 字典）、可选 `scalebar` 覆盖全局；顶层支持 `scalebar`、`merge`（布尔或 `"max"/"mean"/"sum"/"min"/"median"`）、`merge_mode`、`dpi`、`grid_cols`、`grid_rows`、`title`。

- **通道按名对齐**：日志/采集页序被打乱时，用 OME-XML `Channel Name` 或侧车 JSON 通道名匹配 `figure.json` 的通道名，不按页序臆测；完全无通道名时才用页序兜底。
- 若 `figure.json` 给出了**具名通道清单**，它限定展示哪些通道（以及 Merge 使用哪些通道）；不要额外展示清单外的采集页。未给具名清单时展示全部页。
- 通道名匹配支持去空格/大小写归一与包含匹配兜底。

### 4.2 元数据与单位换算

按优先级合并：TIFF 内嵌 OME-XML → 同名侧车 JSON（`x.json` / `x.ome.json`）→ 共享 `ome.xml`（多个 `<Image>` 按 TIFF 名/Image Name 匹配）。支持：

- 物理尺寸：OME `PhysicalSizeX/Y` 与 `PhysicalSizeXUnit/YUnit`；JSON 别名 `physical_size_x`、`pixel_size_x`、`pixel_size_um`、`pixel_size_nm`、`nm_per_px`、`pixelWidth`、`dx` 等；嵌套在 `pixel_size`/`physical_size`/`metadata`/`properties` 包裹内也能找到。
- 单位：`µm/um/micron/micrometer`、`nm`、`mm`、`m`、`cm`、`inch`；**`px`/pixel 不是物理标定**，遇到 `px` 或完全缺失物理尺寸时：`pixel_size_um_per_px = null`、不绘制比例尺、不编造数字，并在 `limitations` 记录原因。
- 位深：显式 `bit_depth`/`bits`/`bits_per_sample`/`BytesPerPixel`（×8，例如 2→16）优先；否则由 TIFF `BitsPerSample`/dtype 推断。侧车 JSON 的显式值覆盖 dtype 推断（例如 12 覆盖 16）。
- X/Y 各向异性：分别换算与记录 `pixel_size_um_per_px_x`、`pixel_size_um_per_px_y`；**水平比例尺长度按 X 轴**计算。

### 4.3 显示范围、伪彩与 Merge

- **同一通道跨样品统一显示范围**：`figure.json` 显式指定的范围优先（跨样品取并集/极值）；否则对该通道所有样品的像素合并后取 0.1%–99.9% 分位（稳健范围），所有样品共用。记录在 `figure_info.json` 的 `display_range_by_channel`（按归一通道名）与每个 panel 的 `display_range`。
- **伪彩颜色优先级**：`figure.json` 通道颜色 > OME `Channel Color`（支持 `#RRGGBB`、`#RGB`、`#RRGGBBAA`、`rgb()/rgba()`、`{r,g,b}`、颜色名、OME 十六进制/十进制整数）> 染料/通道名兜底（DAPI 蓝、GFP/FITC 绿、RFP/mCherry 红、Cy5 品红、YFP 黄等）。记录为 0–1 RGB 三元组（保留 3 位小数）。
- **Merge**：每个样品在展示完各单通道后追加一格 `Merge`；合成模式按 `merge`/`merge_mode` 取 `sum`/`max`/`mean`/`min`/`median`，逐像素在 0–1 上合并（sum 截断到 1），记录 `is_merge=true` 与 `merge_mode`。`merge:false` 不输出 Merge 格。

### 4.4 比例尺

- 物理长度：`figure.json` 指定 `length` + `unit` 时按单位换算为 µm（`nm/mm/…`）；未指定时按面板宽度的约 20% 自动选 `1/2/5×10^k µm` 的整值。
- 像素长度：`scale_bar_px = scale_bar_um / um_per_px_x`，记录与绘制使用**同一个四舍五入后的整数像素值**；`figure_info.json` 记录 `scale_bar_um/scale_bar_px/scale_bar_color/scale_bar_thickness/scale_bar_position/scale_bar_label`。
- 样式：`color`（默认白色）、`thickness`（默认 3 px）、`position`（`left/right/center` + `top/bottom`，支持 `bottom-right` 等合并写法）、`label`（默认自动文本如 `10 µm`）；全局设置可被样品级 `scalebar` 覆盖。
- 缺失物理标定：`scale_bar_um=null`、`scale_bar_px=null`，图上不画比例尺。

### 4.5 版面与图稿一致性（不可违反）

- **保留完整视野与原始纵横比**：不裁剪、不非等比拉伸；每个 panel 按源图像**原生分辨率 1:1** 放置（`display_scale=1`、`panel_size_display_px == panel_size_source_px`）。混合尺寸时按每列/每行最大值对齐网格。
- 网格：`grid_cols` 指定列数；未指定时 `ceil(sqrt(panels))`；每样品依次为各通道 + Merge。
- `figure.svg`：显微图为嵌入的 base64 PNG（逐 panel 或整幅），**文字为可编辑 `<text>`**，比例尺为矢量 `<rect>`；布局坐标写入 `figure_info.json` 的 `panels_svg_geometry`。
- `figure.pdf` 与 `figure.png`（300 dpi，写 pHYs）：渲染**与 SVG 完全相同的整幅版面**——包含面板标签、比例尺矩形与比例尺文字（位图字体），不只是原始显微面板；`figure.png` 像素尺寸 = 画布像素尺寸。
- `figure_info.json`：`case_id`、`title`、`dpi`、`merge/merge_mode`、`layout{rows,cols,canvas_size_px}`、`display_range_by_channel`、`panels[]`（sample/channel/file/color/display_range/bit_depth/pixel_size*/scale_bar*/display_scale/panel_size_*/is_merge）、`samples[]`、`channels{}`、`output_files`、`limitations`。
- 绝不用生图模型重绘或篡改显微结构；不做细胞计数、图像分割、临床/病理诊断。

## 5. `result.json` 统一约定

脚本在启动时先写出可解析的骨架（`status: "partial"`），完成后再写最终结果；异常时也尽量保留结构化 `result.json`。

- 顶层必有：`case_id`（来自 `case.json`，逐字节一致；其次 `figure.json`/环境变量/目录名）、`status`（`complete`：全部产物与契约字段齐全；`partial`：缺少部分输入/有失败；`input_error`：无可用 TIFF）、`produced_files`/`output_files`、`figure_info`、`limitations`、`notes`。
- `case.json` 的 `output_contract` 形状全部支持：字段名数组、`{字段: 类型}` 映射、JSON Schema `{type, required, properties}`、`{fields: [...]}`。**所有必填/声明字段都在 `result.json` 顶层**并有真实推导值（别名解析：`pixel_size_um_per_px`、`bit_depth`、`display_range_by_channel`、`scale_bar_um`、`scale_bar_px`、`channel_mapping`、`output_files`、`figure_svg/pdf/png`、`channels`、`samples`、`panels`、`dpi`、`merge`、`merge_mode`、`layout`、`limitations`、`status` 等），再按声明类型做类型对齐。
- 若 `additionalProperties: false` 的严格契约：只保留 `case_id`、`status` 与契约声明字段，避免多余键被拒。
- 不用 `0`/占位符冒充未测得的数值；缺失标定用 `null` 并在 `limitations` 说明。最后必须跑第 3 节 `final_check.py` 直到 `pass`。

## 6. 输出五件套

| 文件 | 内容 |
|---|---|
| `figure.svg` | 完整组图，显微面板为内嵌 PNG，标签/比例尺文字为可编辑文本，比例尺为矢量矩形 |
| `figure.pdf` | 同版面 PDF（含标签与比例尺，画布尺寸按 dpi 换算为 pt） |
| `figure.png` | 同版面 300 dpi RGB PNG（pHYs 记录 dpi） |
| `figure_info.json` | 本次实际使用的像素尺寸、位深、显示范围、颜色、比例尺、版面几何与 limitations |
| `result.json` | 平台统一结果（见第 5 节） |

## 7. 常见故障排查

- `python3: can't open file '/app/work/scripts/make_figure.py'`：cwd 不是 Skill 目录；用第 1 节得到的 `$SKILL_DIR/scripts/make_figure.py` 绝对路径。
- 找不到输入：先 `ls -la /input`；若输入在 `/app/input` 或 `case.json` 的 `files` 列表指向子目录，脚本会递归/按引用查找；也可手动把 `<输入目录>` 传为实际目录。
- `final_check` 报 `case_id` 不匹配：以 `case.json` 的 `case_id` 为准，重新运行脚本（不要手填占位符）。
- `final_check` 报缺字段：查看 `/app/output/figure_info.json` 与 `result.json` 已有别名值，把真实值以契约字段名补到 `result.json` 顶层；若契约字段是全新名字且与 figure_info 无关，按类型给出真实可推导值，无法推导则在 `limitations` 说明。
- 无物理尺寸元数据：这是数据本身的限制，保持 null 与空比例尺，不要凭图像宽度猜 µm。
- 只处理纯灰度 TIFF；压缩支持未压缩/Deflate/LZW/PackBits，支持小端与大端、单页与多页、8/16/32 位。遇到损坏文件会跳过并在 `limitations` 记录。
