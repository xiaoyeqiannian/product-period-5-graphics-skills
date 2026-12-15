# 科研绘图 S06「规范导出与文件检查」Skill

一个可复用的 Skill，指导 AI 用确定性脚本把 matplotlib 科研图按给定规范导出为
TIFF/PDF/EPS，并真实回读文件、逐项核对（`preflight.json`）与交 `result.json`。

## 结构

- `SKILL.md` — 入口（含 name/description frontmatter），操作契约与步骤。
- `scripts/export_artwork.py` — 导出 + 预检 + result.json 的确定性脚本。
- `references/output-schema.md` — preflight/result 的口径说明。
- `SUBMISSION.md` — 任务边界 / 设计 / 验证说明。

## 用法

```bash
python3 scripts/export_artwork.py <要求.json> <作图脚本.py> <输出目录> [--case-json /input/case.json]
```

要求 JSON 最小示例：

```json
{"file_name":"fig1.tiff","format":"tiff","size":{"width":8,"height":6,"unit":"cm"},
 "dpi":300,"color_mode":"RGB","compression":"lzw","transparency":false}
```

作图脚本需定义 `make_figure()` 并返回 `matplotlib.figure.Figure`。

## 依赖

Python 3.9+、matplotlib、Pillow、numpy（评测容器 `/app` 已含）。无外部 PDF 渲染库依赖
（PDF/EPS 回读用字节级解析）。