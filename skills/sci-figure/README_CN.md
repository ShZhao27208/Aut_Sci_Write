# sci-figure 使用指南

从学术论文 PDF 中提取高分辨率图片。

> **许可说明**：sci-figure 使用 AGPL-3.0-or-later 许可。它依赖 AGPL 许可的 [PyMuPDF](https://pymupdf.readthedocs.io/)，并内置了来自 [zotero-figure](https://github.com/MuiseDestiny/zotero-figure)（AGPL-3.0-or-later）的 DocLayout-YOLO 模型。

## 安装

```bash
pip install -e .
```

安装后可使用 `sh-sci-fig` 命令。DocLayout-YOLO 版面模型（19 MB ONNX）已随包内置，无需下载，也不需要 OCR。

## 工作原理

1. 每页渲染为 640 像素，交给内置的 DocLayout-YOLO 模型检测图片区域（模型和阈值与 zotero-figure 相同）。
2. 题注直接从 PDF 文字层读取，不用 OCR。只有以 `Fig. N` / `Figure N` / `图 N` 开头、且与正文有区别（加粗、字号更小或带 `|` `:` `.` 分隔符）的文本块才算题注，所以 "Figure 5 shows ..." 这类正文句子不会被误判。
3. 每个图片区域与其下方最近的题注配对；侧边题注（Nature 版式）则与顶端对齐的题注配对。共用一个题注的多个区域合并为一张图。
4. 裁剪框会补上模型框切掉的坐标轴标签和子图字母，不会压到自己的题注，然后按指定 DPI 从 PDF 矢量内容渲染，并去掉白边和期刊分隔线。

## 用法

```bash
sh-sci-fig <input.pdf> (--list | --all | -f N) [选项]
```

| 选项 | 简写 | 说明 | 默认值 |
|------|------|------|--------|
| `<input>` | | PDF 文件路径 | 必填 |
| `--list` | `-l` | 列出检测到的图片、页码和题注 | |
| `--all` | | 提取全部图片 | |
| `--figure` | `-f` | 按编号提取一张图（`3`、`S2`） | |
| `--subfigure` | `-s` | `-f` 所指图片的子图字母（检测到子图时可用） | 整张图 |
| `--output` | `-o` | 输出目录 | `.` |
| `--dpi` | `-d` | 渲染分辨率 | 600 |
| `--format` | | `png` 或 `jpg` | png |
| `--json` | | 以 JSON 输出结果（编号、页码、坐标、题注、文件） | |
| `--quiet` | `-q` | 不输出进度信息 | |

## 示例

```bash
sh-sci-fig paper.pdf --list
sh-sci-fig paper.pdf --all -o ./figures
sh-sci-fig paper.pdf -f 3 -d 300
```

输出文件名为 `figure_<编号>.png`（子图为 `figure_3c.png`）。同一编号出现两次（续图）时，第二张加 `_2` 后缀。

## 错误处理

| 情况 | 处理方式 |
|------|----------|
| 找不到指定编号 | 退出码 1，并列出检测到的编号 |
| 有题注但没检测到图片区域 | `--list` 中会标出，不做猜测 |
| 没有文字层的扫描版 PDF | 找不到题注，不返回图片 |
| 加密 PDF | 退出码 1 并报错 |

## 许可证

AGPL-3.0-or-later，与 Aut_Sci_Write 其余部分相同。见 [LICENSE](LICENSE) 和仓库根目录的 `NOTICE`（第三方组件说明）。
