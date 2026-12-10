# Aut_Sci_Write 项目速览（供 AI/复用参考）

> 目的：让 agent 不读源码即可定位模块、入口和数据流。版本 1.9.0（package.json / .claude-plugin/marketplace.json）。许可证 AGPL-3.0-or-later。

## 1. 定位
Claude Code 学术技能套件（Claude plugin + npm 包 `shuozhao-academic-skills`）。由 9 个独立 skill 组成，每个 skill = `SKILL.md`（触发词 + agent 操作说明）+ `_meta.json` + Python 脚本。Skill 之间大多只通过文件（PDF / JSON / Markdown）串联；唯一的 Python 级依赖是 sci-html 和 sci-ppt 导入 `sci_figure.extractor` 取图。

- 语言：Python ≥3.10（CI 测 3.10/3.11/3.12），Node ≥18 只用于配置初始化和 skill 列表。
- 依赖：根目录 `requirements.txt`（PyMuPDF、pdfplumber、onnxruntime、python-pptx、pydantic、requests、bs4、pycryptodome 等）。
- Lint：`ruff.toml`（py310, line-length 120）。

## 2. 目录结构
```
.claude-plugin/marketplace.json  # 插件注册，列出 9 个 skill 路径
index.js / init-env.js           # Node：init-env.js 中的 SKILL_ENV_SPEC（各 skill 需要的环境变量）+ 生成统一 .env
skills-cli.js                    # Node：解析 SKILL.md frontmatter，list/search skill
scripts/                         # 兼容包装器（runpy 转发到 skills/ 下对应脚本）
skills/_shared/env_config.py     # 统一配置读取（见 §4）
skills/sci-*/                    # 9 个 skill
tests/                           # 顶层 unittest（search、extract、review 校验、config/cache、harvester）
Dockerfile / docker-compose.yml / docker-entrypoint.sh
examples/                        # 示例 PPTX 与截图
LICENSE / NOTICE                 # AGPL-3.0 全文；贡献者与第三方组件说明
```

## 3. 模块一览

| Skill | 功能 | 入口（CLI） | 关键文件 | 输出 |
|---|---|---|---|---|
| sci-search | 多源文献检索 + 期刊指标 | `python skills/sci-search/sci_search.py "<query>" [--source all\|arxiv\|pubmed\|wos\|springer\|scopus\|semantic_scholar\|openalex] [--limit N] [--output f.md]` | `sci_search.py`（单文件，每个数据源一个 `*Fetcher` 类；`dedupe_results`、`format_markdown`、`PaperLibrary` 缓存）、`journal_db.json`（IF/分区） | stdout/Markdown；缓存到 `library.json` |
| sci-download | 按标识符下载 PDF | `python skills/sci-download/sci_download.py <DOI\|arXiv\|PMCID\|PMID\|中文题名> [-s source] [-o dir]`；`--search Q -s src`；`--status` | `sci_download.py`（路由）、`config.py`、`<source>_download.py` ×8、`cnki_download.py`（最大，HTML 解析）、`webvpn_crypto.py` + `schools.json`（高校 WebVPN） | PDF 文件 + JSON 结果 |
| sci-zotero | Zotero Web API 管理 | `python skills/sci-zotero/zotero.py <cmd>`，cmd：`items/search/get/collections/tags/children/add-doi/add-isbn/add-pmid/check-pdfs/crossref/find-dois/fetch-pdfs` | `zotero.py`（单文件，`cmd_*` 函数一一对应子命令） | Zotero 库变更 / stdout |
| sci-extract | 论文采集 + 洞察提取 | ① `python skills/sci-extract/harvest_paper.py <DOI\|PMID\|PMCID\|arXiv\|标题> [--batch f] [--output-dir d] [--skip-pdf] [--skip-figures] [--sources]` ② `python skills/sci-extract/extract_core_insights.py <pdf\|dir> [--batch] [--format json\|markdown\|csv] [--paper-type auto\|research\|review]` | `harvest_paper.py` + `harvester/`（见 §5.2）；`extract_core_insights.py`（`CoreInsightsExtractor`，本地 PDF 规则提取） | ① `sci_extract_out/<slug>/` ② JSON/MD/CSV |
| sci-figure | PDF 图片提取（默认 600 DPI） | 需先 `pip install -e skills/sci-figure`；`sh-sci-fig <pdf> (--list\|--all\|-f N) [-s a] [-o dir] [-d DPI] [--format png\|jpg] [--json]`；或 `python skills/sci-figure/scripts/extract_figure.py ...` | `sci_figure/`：`detector.py`（内置 DocLayout-YOLO ONNX 版面检测）、`captions.py`（从 PDF 文字层读题注）、`extractor.py`（图与题注配对、裁剪、矢量渲染）、`cli.py`；模型文件在 `sci_figure/models/`（19 MB，SHA-256 校验） | PNG/JPG |
| sci-html | PDF/Markdown → 离线 HTML 幻灯片 | `sci-html generate <md\|txt\|json> -o dir [--theme academic-blue\|journal-dark]`；`sci-html paper <pdf> -o dir [--dpi 300] [--max-figures 6] [--no-figures] [--paper-type auto\|research\|review]`；无安装时用 `scripts/generate_html_deck.py` | `src/sci_html/`：`cli.py`、`parser.py`（文本→`Deck`）、`models.py`（`Deck`/`Slide`）、`renderer.py`（`render_deck`，按 slide 类型 cover/toc/section/content/figure/split/summary/ending 渲染）、`paper_pipeline.py`（PDF→洞察→Deck）、`integrations/extract/core_insights.py`（sci-extract 提取器的内置副本）、`templates/`（`index.html.j2`、`deck.js`）、`themes/*.css` | `dir/index.html` + `dir/assets/` |
| sci-ppt | Agent 编写版面 JSON → PPTX | 需先 `pip install -e skills/sci-figure -e skills/sci-ppt`；`aut-sci-ppt figures <pdf>`；`aut-sci-ppt check <deck.json>`；`aut-sci-ppt build <deck.json> -o x.pptx`；`aut-sci-ppt preview x.pptx`；`aut-sci-ppt schema` | `src/aut_sci_ppt/`：`spec.py`（版面树 Pydantic 模型）、`engine.py`（布局与溢出报告）、`measure.py` + `textfit.py`（真实字体测量）、`chrome.py`、`checks.py`（越界/重叠/留白检查）、`render.py`、`assets.py`（经 sci-figure 取图、mathtext 公式）、`build.py`、`main.py`；`references/layout-guide.md`（给 Agent 的版面规格） | `.pptx` |
| sci-review | 综述写作 + 审稿回复 | 主要靠 SKILL.md 提示词；`python skills/sci-review/scripts/validate_review_output.py --case <c> --output f.md` / `--list-golden` | `references/`（rebuttal-guide、section-guide、word-choice）、`templates/`（literature-review、rebuttal）、`tests/golden_cases.json` | Markdown |
| sci-polish | 去 AI 痕迹 + 8 维润色 | 主要靠 SKILL.md；`scripts/ai_score_estimator.py`（启发式 AI 分）、`scripts/validate_polish_output.py`（句长突发度、Tier1 词、LaTeX 保护、报告格式） | `references/`（AI 检测模式、去 AI 策略、词表、`journal-style-db.json`）、`templates/polish-report.md` | 润色文本 + 报告 |

## 4. 配置（所有 skill 共用）
- 唯一配置文件：`~/.aut_sci_write/.env`（可用 `AUT_SCI_WRITE_ENV_DIR` 改目录）。不存在时 `skills/_shared/env_config.py:ensure_env_dir` 或 `node init-env.js` 自动生成模板；`init-env.js` 还会迁移旧的 `skills/<skill>/.env`。
- 取值优先级：**进程环境变量 > 统一 .env > 默认值**（`get_env_value`）。
- 各 skill 通过 `importlib` 按路径加载 `_shared/env_config.py`，找不到则退回自带的 `_parse_env_file`（sci-search、sci-zotero、sci-download/config.py、sci-extract/harvester/env.py）。
- 变量清单（权威来源 `init-env.js:SKILL_ENV_SPEC` 与 `.env.example`）：
  - search：`WOS_API_KEY SCOPUS_API_KEY SPRINGER_API_KEY SPRINGER_OA_API_KEY SEMANTIC_SCHOLAR_API_KEY OPENALEX_EMAIL NCBI_API_KEY NCBI_EMAIL NCBI_TOOL`
  - download：`ELSEVIER_API_KEY ELSEVIER_INSTTOKEN IEEE_API_KEY UNPAYWALL_EMAIL`（NCBI 共用）
  - zotero：`ZOTERO_API_KEY ZOTERO_USER_ID | ZOTERO_GROUP_ID`
- sci-search 缓存目录：`AUT_SCI_WRITE_DATA_DIR/sci-search`，否则 Linux `$XDG_DATA_HOME/aut_sci_write/sci-search`，Windows `%LOCALAPPDATA%/Aut_Sci_Write/sci-search`。

## 5. 关键流程节点

### 5.1 sci-download 路由（`sci_download.py:route_identifier`）
1. 去掉 `https://doi.org/` / `doi:` 前缀。
2. arXiv ID（`\d{4}\.\d{4,5}`、`arXiv:`、arxiv.org 链接）→ arxiv；`PMC\d+` 或 7–8 位数字 → pubmed；含中文 → cnki。
3. DOI 前缀：`10.1016`→elsevier，`10.1038`/`10.1007`→springer，`10.1109`→ieee。
4. 其他 DOI → `_waterfall_download`：Unpaywall → Semantic Scholar，返回 `tried` 列表。

### 5.2 sci-extract 采集管线（`harvest_paper.py:harvest`）
```
identify.classify(input) → PaperRef（DOI/PMID/PMCID/arXiv/标题；标题走 _resolve_by_search 选候选）
→ metadata.collect()     # arXiv / Crossref 先行，再并发 OpenAlex 等，Elsevier 可选；合并为 PaperMetadata
→ fulltext.retrieve()    # XML 按保真度：pmc_bucket → pmc → europepmc → crossref_xml → [elsevier] → [springer_oa]；命中即停；再收集合法 PDF 候选
→ jats 解析 XML → Document（正文/图/参考文献）
→ figures.download_pdf() + pdf_text.parse()   # 无 XML 时用 PDF 文本兜底，并校验页数
→ figures.download()     # 优先出版商/OA 包（oa_package.fetch），否则从 PDF 截图
→ render.render_all()    # 写出文件
```
输出目录 `sci_extract_out/<paper_dirname>/`：`raw.md`（英文原文）、`metadata.json`、`fulltext.xml`、`paper.pdf`、`figures/`、`_analysis_prompt.md`。**`analysis.md` 由宿主 agent 按 prompt 写**，脚本不生成；`render.py` 中的中文状态常量（如「论文全文已提取（包括图片）」）用于报告全文获取结果。论文类型（research → Heilmeier 分析，review → 领域图谱）由 `classify_paper_type` 判定。

### 5.3 sci-figure 提图（`extractor.py:FigureExtractor`）
```
每页 → captions.find_captions()   # 文字层中以 Fig./Figure/图 N 开头、且与正文格式不同的块；同一顶边的跨栏续行合并
     → detector.LayoutModel.detect() # 页面渲染为 640px，DocLayout-YOLO 推理，取 figure 框（score>0.25 为主，0.1–0.25 仅补漏）
     → _assign()                     # 框与其下方最近题注配对；无则与顶端对齐的侧边题注配对；多个框共用一个题注则合并
     → _PageInk.grow() + _clamp()    # 补回被切掉的坐标轴标签/子图字母，不压到题注
render() → 按 DPI 从矢量内容渲染 → 去白边和期刊分隔线 → PNG/JPG
```
有题注但没检测到框的记在 `unmatched`，不做猜测；没有文字层的扫描版 PDF 返回空。

### 5.4 sci-html paper 管线（`paper_pipeline.py`）
PDF → `CoreInsightsExtractor`（内置副本）提取洞察 → 可选经 sci-figure 提图（`--dpi 300`，最多 6 张，页码从 1 起）→ 组装 Markdown 大纲 → `parse_deck` → `render_deck`（拷贝主题 CSS、`deck.js` 到 `assets/`）。提图失败不阻断生成，错误写进 `figure_manifest.json` 并在 CLI 提示。

### 5.5 sci-ppt 管线（`build.py`）
Agent 读论文后写 `deck.json`（每页内容 + 自由版面树）→ `engine.Layout` 逐页测量并放置，内容放不下时报告所需与可用空间 → `checks` 检查越界、重叠和大块留白 → 有错误则不写文件，否则 `render.write_pptx` 输出原生可编辑 PPTX。
- 版面节点：`row`/`column`（gap、padding、fill、accent、justify）、`text`、`figure`、`stat`、`table`、`math`、`rule`、`spacer`；各文字角色的字号范围在 `theme.py:ROLES`。
- 排版规则：文字不会缩到角色最小字号以下；图片不裁不拉伸；一栏无弹性子节点时整栏文字按同一倍数放大（≤1.35×），并排的栏共享倍数。
- 图片按图号经 sci-figure 提取，按 PDF 哈希 + DPI 缓存到 `~/.cache/aut_sci_write/sci-ppt/`；公式用 matplotlib mathtext 本地渲染。
- 字体测量：Latin 用 Arial、中文用微软雅黑，本机缺字体时依次退回 Liberation Sans / 思源黑体。

### 5.6 典型组合
`sci-search`（找文献）→ `sci-download`（拿 PDF）→ `sci-zotero add-doi`（入库）→ `sci-extract`（解读）→ `sci-figure`（截图）→ `sci-html` / `sci-ppt`（汇报）；写作阶段用 `sci-review`、`sci-polish`。

## 6. 测试与 CI（`.github/workflows/ci.yml`）
- `npm test` 等价于四组 unittest：`tests/`、`skills/sci-html/tests`、`skills/sci-figure/tests`、`skills/sci-ppt/src/aut_sci_ppt/tests`。
- CI 另外：`ruff check .`（含 EXE001，带 shebang 的脚本须保持可执行位）；`pip install -e` sci-html/sci-figure/sci-ppt；`validate_review_output.py --list-golden`；对 extract_figure / generate_html_deck / sci_download 跑 `--help` 冒烟；构建 sci-html wheel 并渲染一个 Markdown 验证打包资源。

## 7. Docker
- 多阶段构建，基础镜像 python:3.11-slim（华为云镜像源），运行时装 Node 20，非 root 用户 `scientist`。
- 挂载：`./data → /data`；命名卷 `aut-sci-config → /home/scientist/.aut_sci_write`（持久化 .env）。API key 通过 compose `environment` 从宿主 `.env` 注入。
- `docker-entrypoint.sh`：运行 `init-env.js`，打印 key 配置状态，然后 `exec "$@"`。

## 8. 复用注意
- 每个 skill 可单独拷走：复制 `skills/<skill>/` + `skills/_shared/env_config.py`（没有也能工作，会退回本地 `.env` 解析）。
- sci-html 的 `integrations/extract/core_insights.py` 是 sci-extract 提取器的独立副本，修改提取逻辑时两处要同步。
- sci-html 的 `templates/`、`themes/` 在 skill 根目录和 `src/sci_html/` 下各有一份；代码和打包都只用 `src/` 内那份，改样式时改那里。
- sci-figure 被 sci-html、sci-ppt 导入：改 `Figure` 字段或 `FigureExtractor.detect()/render()` 签名时，同步这两处及其测试。
- sci-download 用平级 import（如 `from config import load_config`），需直接运行脚本，或把该目录加入 `sys.path`。sci-search 只用标准库（urllib），单文件即可复用。
- 代码需兼容 Python 3.10（例如用 `timezone.utc`，不要用 `datetime.UTC`）。
- License：整个项目为 AGPL-3.0-or-later（见 `LICENSE`、`NOTICE`）；v1.8.x 及以前为 MIT。内置模型来自 zotero-figure（AGPL），PyMuPDF 为 AGPL。
