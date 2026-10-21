# 工作日志

本目录用于归档 Couple AI 项目的开发工作日志，按日期命名，一篇日志对应一个开发日。

## 日志索引

| 日期 | 主题 | Markdown | Word |
| :--- | :--- | :--- | :--- |
| 2026-10-15 | 多轮对话管理、情侣空间历史隔离与异常回滚机制 | [2026-10-15_工作日志.md](2026-10-15_工作日志.md) | [2026-10-15_工作日志.docx](2026-10-15_工作日志.docx) |
| 2026-10-21 | 数据模型设计、服务层与 FastAPI 服务化 | [2026-10-21_工作日志.md](2026-10-21_工作日志.md) | [2026-10-21_工作日志.docx](2026-10-21_工作日志.docx) |

## 目录结构

```text
工作日志/
├── README.md                          # 本文件，日志索引
├── 2026-10-15_工作日志.md              # 日志正文（纯文字）
├── 2026-10-15_工作日志.docx            # 由 Markdown 导出的 Word 版本（含配图）
├── 2026-10-21_工作日志.md              # 第二次开发（跨 10-18 至 10-21）
├── 2026-10-21_工作日志.docx
├── images/                            # 配图，供导出 Word 时嵌入
│   ├── 2026-10-15_今日工作思维导图.png
│   └── 2026-10-15_异常回滚流程图.png
└── tools/                             # 导出工具，与具体日志无关
    ├── md2docx.py                     # Markdown → Word
    └── mermaid-shot.mjs               # mermaid 源码 → PNG
```

## 命名约定

- 日志正文：`YYYY-MM-DD_工作日志.md`
- 配图：`YYYY-MM-DD_<图名>.png`，统一放在 `images/` 下
- 每篇日志固定包含七个小节：今日工作目标、今日完成工作、遇到的问题与分析、学习收获、当前项目进度、下一步工作计划、今日总结

## 图表约定

**图只出现在 Word 里，Markdown 保持纯文字。**

图片放在 `images/`，在 Markdown 里用一行 HTML 注释指定插图位置和图题：

```markdown
<!-- docx-image: images/2026-10-15_异常回滚流程图.png | 图 2　ask() 异常回滚流程图 -->
```

`<!-- ... -->` 是 HTML 注释，Typora / VS Code / GitHub 都不会显示它，只有导出工具会读。
`|` 后面的图题可以省略，写成 `<!-- docx-image: images/xxx.png -->` 即可。

## 导出 Word

```bash
.venv/bin/python 工作日志/tools/md2docx.py 工作日志/2026-10-15_工作日志.md
```

需要 `python-docx`：`pip install python-docx`（已装在项目 `.venv` 里）。

要新增一张图时，用 mermaid 写结构图，再渲染成 PNG 放进 `images/`：

```bash
node 工作日志/tools/mermaid-shot.mjs 图源.mmd 工作日志/images/新图.png
```

`mermaid-shot.mjs` 用本机 Chrome 截图，不需要联网，也不需要 puppeteer。

导出的 Word 文档里，目录是一个真正的 Word **域**：打开文档时会自动更新（或按 `F9` /
右键「更新域」），生成带页码的目录。
