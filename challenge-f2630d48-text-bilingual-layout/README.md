# 科研图稿文字修正与中英双语排版（G04）

可复用的 Skill：指导 AI 按给定正确文字 / 中英对照表修正科研图片文字标签，并完成中文/英文/中英双语排版，同时保持非目标图形与关系不变。

## 结构

```
.
├── SKILL.md               # 入口（含 name/description YAML frontmatter）
├── SUBMISSION.md          # 评审说明（好任务 / 好作品 / 好效果）
├── GITHUB_URL.txt         # 公开作品链接（第 1 行链接，第 2 行本包内相对路径）
├── README.md              # 本文件
├── references/
│   └── output-schema.md   # result.json 契约模板（case_id + status + output_contract）
└── scripts/
    ├── fix_svg_text.py    # 矢量(SVG)文字标签确定性替换 + 换行排版
    ├── fix_raster_text.py # 栅格(PNG/JPG)标签框局部涂盖 + 重绘（PIL）
    └── verify_figure.py   # 交付前核对（文本就位 / 非文本不变 / 语言标记）
```

## 用法（Harbor 与本地等价路径）

Harbor 里读 `/input/case.json`、`/input/task.md` 与引用的原图；从 `case.json` 提取编辑清单并写成 `edits.json`，即可只调用脚本链完成一次确定性修改：

```bash
# 1) 从 case.json 归一化出 edits.json（见 SKILL.md「工作流 1」），例如：
cat > edits.json <<'EOF'
{"lang":"en","edits":[{"match":"Temprature (°c)","replace":"Temperature (°C)","wrap":18,"font":"Arial"}]}
EOF

# 2) SVG 精确替换
python3 scripts/fix_svg_text.py --edits edits.json --src 原图.svg --out 输出.svg

# 3) 交付前核对
python3 scripts/verify_figure.py --edits edits.json --src 原图.svg --out 输出.svg --lang en
```

栅格图分支：

```bash
python3 scripts/fix_raster_text.py --edits raster_edits.json --src 原.png --out 输出.png
# raster_edits.json 每项需含 box=[x,y,w,h]、replace，可选 fill/color/size/font
```

最终仍须按 `output_contract` 写图与 `/app/output/result.json`（含 `case_id` 与全部字段）；脚本只做文字与核对，不替代 `result.json`。

## 边界

- 只改指定文字标签；矢量路径下非文本节点逐字节保持不变。
- 替换文字/术语/语言版本一律以输入给定为准，不自行翻译、不删限定语、不因提问语言篡改图稿语言。
- 只产案例要求的语言版本，不额外生成未要求版本。