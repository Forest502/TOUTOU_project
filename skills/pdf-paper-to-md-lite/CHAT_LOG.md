# 聊天日志：PDF 论文转 Markdown 小工具

> **仓库版说明**：本日志记录的是开发机 `E:\1215pdf-md` 上的构建过程；打包进仓库后目录调整为 `skills/pdf-paper-to-md-lite/`（核心包位于 `scripts/pdfmd/`，入口为 `scripts/convert.py`、`scripts/gui.py` 与对应 `.bat`），命令路径请以同目录 `README.md` 与 `SKILL.md` 为准。样例 PDF 与 `output/` 未随仓库提交。

- **会话日期**：2026-12-15（本机时间约 19:34–20:51）
- **日志整理日期**：2026-12-16
- **项目目录**：`E:\1215pdf-md`
- **日志用途**：记录用户提问、方案取舍、实施过程、交付物、测试结果与已知问题，方便下次继续优化时快速接上上下文。

---

## 一、用户提问与确认时间线

### 第 1 轮：用户提出需求

> 帮我开发一个小工具，可以把pdf格式的论文转换成md格式；先给我提供一个方案，我们确定好制作思路以后再动手制作

**助手做了什么**

- 检查了工作目录（空目录）和本机环境：Python 3.15.2、Node 24、无 GPU、无 conda。
- 给出了方案对比：
  - 路线 A（轻量规则）：PyMuPDF / pdfplumber + 规则，快、依赖小，但公式不能转 LaTeX、复杂双栏/表格易错；
  - 路线 B（本地文档解析模型）：MinerU / Docling / Marker，效果好但需 PyTorch、模型数 GB、纯 CPU 较慢；
  - 路线 C（在线 API）：按量付费、需上传论文。
- 当时推荐的是“双引擎（fast + hq）+ 统一后处理”，并通过选择题询问了 3 个问题：识别引擎、使用方式、论文类型。

### 第 2 轮：用户的选择（选择题回答）

| 问题 | 用户选择 |
|---|---|
| 识别引擎走哪条路线？ | **只做轻量模式**（PyMuPDF + 规则，不引入 MinerU / PyTorch） |
| 希望怎么使用？ | **桌面界面 + 命令行** |
| 主要转换哪类论文？（多选） | **英文双栏期刊/会议、英文单栏预印本、中文期刊/学位论文、扫描版/图片型 PDF（全选）** |

**助手做了什么**

- 按用户选择把方案收敛为**纯轻量本地版**，并说明取舍：
  - 公式不转 LaTeX，只保留原始字符并标记疑似位置；
  - 扫描版需要额外加一个轻量 OCR 模块。
- 给出定稿方案：PyMuPDF + 规则 + RapidOCR（可选）+ tkinter 界面；输出 `output/<论文名>/<论文名>.md`、`images/`、`meta.json`。
- 再次询问：扫描件是否加轻量 OCR 模块、方案是否可以开始制作。

### 第 3 轮：用户确认开工并提供样例

| 问题 | 用户选择 / 补充 |
|---|---|
| 扫描版 PDF 的 OCR 模块 | **加轻量 OCR 模块（推荐）**（RapidOCR，纯 pip、CPU、中英文） |
| 是否开始制作 | **确认方案，可以开始制作** |
| 补充说明 | “同时我在 `E:\1215pdf-md\sample` 这个文件夹放了一些论文 pdf 格式的文档，你可以用他们做测试” |

**助手做了什么**

- 检查 `sample\`：共 15 个 PDF（`2.1.1.pdf` ~ `2.1.15.pdf`）。
- 环境搭建、代码实现、样例测试、缺陷修复、文档与测试补齐，全部完成后交付（详见下文）。
- 最终将 15 篇样例全部转换到 `output\`，并在回复中汇报了功能、用法、测试结果和限制。

### 第 4 轮：用户提出本次请求

> 把我们的聊天记录整理成一个md格式的聊天日志，写明我提问了什么以及你做了什么交付了什么，这样下次我想要优化这个任务的时候知道从哪里继续

**助手做了什么**：即本文件 `CHAT_LOG.md`。

---

## 二、最终确定的方案（当时约定的范围）

- **定位**：轻量、本地、离线、免费；不引入 PyTorch / 版面大模型 / 在线 API。
- **输入**：单个 PDF 或包含 PDF 的文件夹（CLI 支持 `--recursive`；GUI 文件夹不递归）。
- **页面处理**：
  - 有文本层的页面走 PyMuPDF 直接抽取（秒级）；
  - 无文本层的页面走轻量 OCR（RapidOCR 首选，Tesseract 备选）。
- **后处理**：去页眉页脚/页码/刊头/模板文字/水印；XY-cut 还原阅读顺序；段落合并与中英文断行处理；标题/章节/图表标题识别；图片导出；疑似表格校验；疑似公式统计；质量报告 `meta.json`。
- **输出**：
  ```
  output/<论文名>/
  ├── <论文名>.md       # 可选 YAML front matter + 正文
  ├── images/           # 导出/截取的图片（无图时不创建）
  └── meta.json         # 机器可读的质量报告
  ```
- **v1 明确不做**：公式转 LaTeX、精确公式编号/交叉引用、手写稿和扫描书的精细还原、矢量图重建为可编辑数据、在线 API/LLM 修订（仅预留思路）。

---

## 三、实施过程记录（做了什么）

### 1. 环境搭建

- 本机系统 Python 为 3.15.2，已有 `pymupdf 1.28.2`、`pillow`、`pypdf`、`reportlab` 等；但 `onnxruntime` 暂无 cp315 轮子，RapidOCR 无法直接装到系统 Python。
- 安装 `uv`（PyPI 下载很慢，改用清华镜像下载 wheel 后安装）。
- 用 `uv python install 3.12` 安装 Python 3.12.16，并在项目下建立 `.venv\`：
  - `pymupdf 2.2`
  - `rapidocr 3.10.1`（内置 PP-OCRv6 det/rec + cls 模型，约 31 MB，随包分发）
  - `onnxruntime`
  - 依赖附带 `opencv-python-headless`、`numpy`、`pillow`、`omegaconf` 等
- 本机 `C:\Program Files\Tesseract-OCR\tesseract.exe` 是 Tesseract 5.4.0，只有 `eng`、`osd` 语言包（无 `chi_sim`），作为备选 OCR 引擎接入。
- 结论：`.bat` 入口优先使用 `.venv\Scripts\python.exe`；系统 Python 未改动。

### 2. 样例调研

- `sample\` 共 15 篇：全部是热浪/高温健康/城市热岛主题的英文论文。
- **有文本层 2 篇**：
  - `2.1.1.pdf`（23 页，Elsevier “CORRECTED PROOF”，单栏+图表+表格，正文 8pt，带 59pt 斜向水印 `CORRECTED PROOF`）
  - `2.1.2.pdf`（11 页，Elsevier/Lancet 风格，单栏摘要+双栏正文+侧栏）
- **无文本层 13 篇**（生成器为 `Microsoft: Print To PDF`）：没有文本层，内容是矢量轮廓/图形，不是普通位图扫描；`get_text()` 返回空，但 `get_drawings()` 很多。必须渲染成图后 OCR。
- 样例特征直接影响后续设计：标题与刊头字号接近、页眉页脚位置各刊不同、图中坐标轴/图例也会被 OCR 成文字。

### 3. 代码结构与交付文件

```
E:\1215pdf-md\
├── pdfmd\
│   ├── __init__.py / __main__.py
│   ├── cli.py          # 命令行入口、批量调度、汇总输出
│   ├── gui.py          # tkinter 桌面界面（后台线程 + 队列轮询）
│   ├── pipeline.py     # 主流程编排：预检→抽取/OCR→清理→排序→结构→图片→md/meta
│   ├── extract.py      # 页面分类、PyMuPDF 文本层抽取、表格检测与校验、区域渲染
│   ├── ocr.py          # RapidOCR / Tesseract 适配器、引擎缓存、页面 OCR
│   ├── layout.py       # XY-cut 阅读顺序（干净竖切/横切/软竖切兜底）、段落合并
│   ├── figures.py      # OCR 页面以图/表标题为锚点的区域截取与碎片清理
│   ├── structure.py    # 字号估计、水印/页眉页脚/模板文字清理、标题与章节识别
│   ├── textutil.py     # 文本规范化、断行合并、页眉页脚/模板/标题/图注/公式规则
│   ├── render.py       # Markdown、YAML front matter、meta 渲染
│   └── models.py       # Line / ImageItem / TableItem / Paragraph / PageData / ConversionResult
├── tests\
│   ├── test_textutil.py / test_layout.py / test_structure.py
│   ├── test_figures.py / test_pipeline.py      # 共 34 项测试
├── sample\             # 用户提供的 15 篇样例（未改动）
├── output\             # 15 篇样例的转换结果（约 45 MB）
├── .venv\              # Python 3.12 环境（约 396 MB）
├── 启动工具.bat         # 双击打开桌面界面
├── pdfmd.bat           # 命令行入口包装
├── README.md           # 使用说明
├── CHAT_LOG.md         # 本聊天日志
├── pyproject.toml / requirements.txt / .gitignore
```

### 4. 关键实现与决策

**预检与抽取（`extract.py`、`pipeline.py`）**

- 页面文本（去空白后）少于 20 字符且存在图片或绘图指令 → 判为 OCR 页；完全空白 → 跳过。
- 数字页：`page.get_text("dict")` 按行抽取；行字号按非空白字符加权；加粗/斜体依据 span 的 `flags` 与字体名判断；保留 `block_id` 辅助分段。
- 图片：数字页的 image block 满足最小尺寸（45×40pt）后记录为 `ImageItem`，导出时用 `page.get_pixmap(clip=bbox, dpi=170)` 裁出 PNG；导出失败会从正文移除链接，避免死链。
- 表格：仅数字页调用 `find_tables(strategy="lines_strict")`，做了强校验（行列数、非空率、参考文献误判、单元格平均长度、单元格行数、前两行填充率、表头断词残片等）；不可靠的表格全部放弃、保留为正文并计入警告。`2.1.1` 最终 0 个表格被接受、5 个疑似区域被拒绝；`2.1.2` 无表格。

**OCR（`ocr.py`）**

- 引擎优先级：`auto` → RapidOCR，失败/不可用回退 Tesseract；支持 `--ocr-engine rapidocr|tesseract|none`、`--no-ocr`。
- RapidOCR：整页渲染为 200 DPI PNG（`pix.tobytes("png")`），box 坐标按 `pix.width / page.rect.width` 换算回 pt；行“字号”用文字框高度近似。
- Tesseract：渲染 200 DPI PNG → 调 `tesseract ... tsv` → 按 `(block, par, line)` 聚合成行；自动检测语言包（当前只有 `eng`，使用时给出中文警告）。
- `create_ocr_engine()` 做了进程级缓存，批量时模型只加载一次。

**版面排序（`layout.py`）**

- XY-cut 递归顺序：**干净竖切（完全无元素跨越的栏间距）→ 干净横切 → 软竖切兜底**。
- 软竖切：没有完全贯通的栏间空白时，在投影谷底切一刀（允许极少数突出物，如跨栏的坐标轴标签），按中心点分左右；限制两侧数量/厚度和跨越成本。
- 顺序调整原因：最初“软竖切优先”会把通栏标题/作者行错分到右栏（`2.1.1` 首页标题被拆散）；改为先尝试干净横切后修复。
- 段落合并：
  - 数字页：同 block 合并；不同 block 若样式一致、间距紧贴、上一行未以句末标点结束且下一行像续行（小写/数字/汉字/左括号开头）则合并（解决 PyMuPDF 把同一段落每行拆成不同 block 的问题，并改善中文 PDF）；
  - OCR 页：按行高相对间隙、字号突变、同一行分块、首行缩进断段；大字号标题的相邻行不会因 `med_step` 被误拆；
  - 行文本合并：行尾连字符合并（`ur-`+`ban`→`urban`、`2022-`+`2023`→`2022-2023`、软连字符）、中文之间不插空格、中英文混排留一个空格、全角标点不加空格；
  - 若某行本身是图注开头（`Fig.`/`Table`/`图`/`表` 等），强制另起一段（OCR 常把坐标轴标签和图注并进同一段）。

**文本清理与页眉页脚（`textutil.py`、`structure.py`）**

- 规范化：连字（ﬁ→fi 等）、控制符（`\x01`→© 等）、不换行空格、零宽字符、软连字符。
- 水印过滤：字号 > 正文 2.8 倍（OCR 页 3.6 倍）的行直接丢弃；`CORRECTED PROOF` 等短语在 1.55/1.8 倍以上字号时丢弃。
- 页眉页脚区域常量：
  - `TOP_ZONE = 0.11`（跨页重复检测/页码/栏目标签范围）
  - `TOP_HARD_ZONE = 0.075`（仅凭“小字号 + 位于顶部”就丢弃的硬边界；调小是为了不误删图顶部的面板标签）
  - `BOTTOM_ZONE = 0.925`（分页脚范围；部分期刊页脚在 93% 左右）
  - `BOTTOM_HARD_ZONE = 0.940`（页底硬边界；避免误删底部参考文献）
- 跨页重复签名：数字归一化为 `#` 后比较；重复次数阈值 `max(2, ceil(0.3 × 页数))`；**只对字号 < 正文 1.25 倍的重复行生效**（避免把首页大字号标题误当“重复页眉”删掉，这是 PNAS 样例 `2.1.11` 暴露的问题）。
- 模板文字正则：DOI/URL、`Check for updates`、`Received/Accepted/Published online`、版权/CC、通讯作者、`E-mail address`、期刊主页/Elsevier/ScienceDirect、`Note: Low-resolution images`、`xxx.yyyy.nnnn` DOI 残片、期刊引用格式（`... 2022;28: 100582`）、`N authors contributed equally` 等。
- `Check for updates` 被 OCR 拆成 `Check for` / `updates` 两行时，在小字号（<13pt）下作为残片丢弃（`_BADGE_FRAGMENTS`）。
- 栏目标签（`Article`、`Articles`、`Review` 等，`MARGIN_LABELS`）在页边时丢弃。
- 段落级再查一次 `is_boilerplate`，处理跨多行合并后的出版商标识。

**标题与章节识别（`structure.py`）**

- 正文尺寸：按字符数加权的中位字号（OCR 用行框高度）；数字页与 OCR 页分别统计后取行数多的一类。
- 首页标题：
  - 在首页前 16 个段落、页面高度 62% 以内按 `size × (1 + 0.12×(行数-1)) × (1 + min(字数,100)/200)` 评分；
  - 评分时把紧随其后的“大字号、间距很紧”的续行段落合并计算（解决 `2.1.3` 标题被拆成两段、`2.1.4` 标题两行被拆开后输给期刊名的问题）；
  - 作者块惩罚：OCR 把上标/图标算进行高，作者行字号可能反超标题。用 `_looks_like_author_block` 检测（`a,b` 类上标、`* † ‡`、`iD`、`x, Y` 形式、结尾逗号、逗号多且短块多），命中则评分 ×0.55（修复 `2.1.7` 把作者当标题的缺陷）；
  - 标题段落开头的“小字号 + 短文本”行（如 `Article`）会被去掉；
  - 选中标题后，其前面的刊头/logo/栏目标签所在的 units 全部丢弃。
- 章节规则（按优先级）：
  1. 编号标题：`1` / `1.1` / `1.1.1`（`numbered_heading`，要求字号 ≥ 正文字号×0.93，避免把脚注 `1 The authors contributed equally...` 误判为标题）；
  2. 常见章节名（Abstract、Introduction、Methods、Results、Discussion、References、摘要、引言、参考文献…，含 `Research in context`、`Summary`）；
  3. 字号明显大于正文（数字页 1.16× / OCR 1.28×；更大的给 `##`）；
  4. 数字页加粗短行；
  5. OCR 无编号小标题启发式（仅首页之后或已出现章节标题后；要求 2~12 个词、单行、无句末标点、非公式/网址/数字、首字母大写比例足够；**英文单词数=1 的词不判标题**，避免 `China`、`Beijing` 之类图内标签）。
- 首页在出现真正章节标题（或字号 ≥ 1.75×正文）之前，不启用样式类标题判定，避免把作者行/期刊信息判成标题。
- 参考文献：进入 `## References` 后，后续段落标 `in_references`；若之后又出现一级编号章节或常见非参考文献章节（如 Appendix），会退出参考文献模式。
- 图注：`Fig.`/`Figure`/`Table`/`Box`/`Scheme`/`图`/`表`/`Extended Data Fig.` 等 + 编号 + 分隔符（`.`/`|`/`:` 等；中文图注允许空格）；`Figure 1 shows ...`、`Table 1 reports ...` 这类正文句不匹配。
- 疑似独立公式：短、含 `=` 或高数学符号密度、非自然语言句 → 统计数量与页码写入 `meta.json` 和 YAML warnings（不改写正文）。

**OCR 页面图表截取（`figures.py`）**

这是后期增加的关键优化：无文本层页面里的图/表若不管，图内坐标轴、图例、表格单元格会被 OCR 成大量碎片混入正文（`2.1.9` 首次完整跑出 2302 行 / 75KB）。

做法：

1. 以分类为 `caption` 的图/表标题为锚点，同一行并排的标题归为一组；
2. 跨栏图注续接识别：
   - 上一段未以句末标点结束，右侧同高相邻段以“小写字母/数字/左括号”开头 → 续接（如 `mortality ...`、`80+ (black)...`）；
   - 右侧段以 `b,`、`(b)`、`b)` 等面板编号开头 → 续接（即使上段以句号结束）；
   - 右侧段可能混入前导图内短标签（如 `Time (day)`），会从与图注对齐的行处切开，前导短行留在原段落（通常随后落入截图区域被清理）。
   - 续接内容并入左侧标题段落，原续接 unit 删除，保证图注完整且顺序正确。
3. 窗口宽度：多段合并或标题宽度 ≥ 内容宽度 58% → 通栏；否则用标题附近同栏段落估计栏宽；
4. 图（标题在下）向上找区域：上边界取“标题上方最近的正文样段落/其它标题”的下沿（正文样：宽度 ≥ 0.58×典型段落宽度，标题或≥2行且≥50字符或≥90字符），没有则从硬页眉区下沿（`TOP_HARD_ZONE×H+1`）起、在最高 OCR 文字上方最多留 40pt 余量；对裁剪窗口渲染 120 DPI 灰度图，按行统计墨迹像素（<238 计为墨），从标题上方跳过空白后按行 run 合并（内部空白 ≤ 22pt 合并），要求高度 ≥ 40pt；
5. 表（标题在上）向下找区域：从标题下方跳过空白，按表格行空白带合并（间隙 ≤ 12pt），要求高度 ≥ 24pt；
6. 生效后：在锚点位置（图在标题前，表在标题后）插入 `ImageItem`（命名 `images/fig_pXX_N.png`，alt 为 `Fig. 1（OCR 页面截图）` 之类），并删除中心落在截图区域内的 OCR 碎片段落；与被已截区域重叠 > 60% 的重复锚点跳过；
7. 失败/异常只记录警告，不影响文字转换。

**渲染（`render.py`）与输出**

- YAML front matter（可用 `--no-frontmatter` 关闭）：`title`、`source`、`pages`、`converted_at`、`engine`、`ocr_pages`、`suspected_formulas`、`warnings`（JSON 风格双引号转义）。
- 正文：`#` 标题；`##`/`###`/`####` 章节；图表标题用斜体 `*Fig. 1. ...*`；列表项符号规范化；图片 `![alt](images/...)`；表格 GFM 或 HTML；公式保持原文。
- 数字页图片会就近关联前后 1~2 个 unit 内的图注作为 alt 文本。
- `meta.json`：除 front matter 字段外，还有 `paragraphs`、`headings`、`tables`、`images`、`chars`、`formula_pages`、`references_found`、`ocr_avg_conf`、`body_font_size`、`ocr_captured_regions`、`elapsed_seconds` 等。

**命令行（`cli.py`）与界面（`gui.py`）**

- CLI：`pdfmd <PDF/文件夹>`、`-o/--output`、`--recursive`、`--ocr-engine auto|rapidocr|tesseract|none`、`--no-ocr`、`--dpi`、`--no-tables`、`--no-frontmatter`、`--overwrite`、`--max-pages`、`--quiet`、`gui`、`--version`。
- 批量：自然排序（`2.1.2` 在 `2.1.10` 前）；输出目录重名时追加 `_2`；已存在 md 默认跳过；单篇异常不影响其他。
- GUI：输入选择（单文件/文件夹）、扫描页处理（自动 OCR / 仅文本层）、OCR 引擎、检测表格、YAML 元信息、覆盖已有结果、输出目录、开始/取消/打开输出目录、进度条、日志框、汇总；转换在后台线程，通过 `queue.Queue` 与主线程轮询通信；可选拖拽（`tkinterdnd2` 未安装，装了才启用）。
- 为冒烟测试保留了环境变量钩子：`PDFMD_GUI_AUTOSTART=<pdf路径>`（自动开始）、`PDFMD_GUI_AUTOCLOSE_MS=<毫秒>`（自动关闭窗口）。
- 启动脚本：`启动工具.bat`（切到项目目录后运行 `-m pdfmd gui`）、`pdfmd.bat`（设置 `PYTHONPATH` 后运行 `-m pdfmd %*`，PowerShell 中需写 `.\pdfmd.bat`）。

### 5. 开发中遇到并修复的主要缺陷

1. **空格丢失**：抽取文本时先过滤掉了纯空白 span 再拼接，导致 `This paper reviews` 变成 `Thispaperreviews`；修复为用全部 span 拼文本、只用非空 span 统计字号/加粗。
2. **PyMuPDF 2.2 行为差异**：`.venv` 内为 2.2，系统 Python 为 1.28；`find_tables` 在两者上表现有差异（以 `.venv` 为准）；PDF 每行独立 text object 时 `block_id` 不同导致段落被拆散，引入“紧贴 + 未结束 + 像续行”的跨 block 合并规则。
3. **XY-cut 软竖切顺序**：`2.1.1` 首页标题被软竖切分到右栏、正文读序错乱；改为“干净竖切 → 干净横切 → 软竖切兜底”。
4. **OCR 双栏未分开**：Nature 样例栏间距仅约 6.4pt，最初竖切阈值 6.5pt 导致失败、左右栏逐行交错合并；降低阈值 `VERTICAL_GAP_MIN=4.0`、`VERTICAL_GAP_RATIO=0.008`，并加入软竖切处理跨栏标签。
5. **OCR 标题被拆段**：大字号标题两行的行步长大于正文中位步长，旧的 `step > 1.45×med_step` 规则误拆；改为按“当前行自身高度”比较间隙，去掉大字号步长规则，并加入字号突变断段（如 `Article` → 标题）。
6. **页眉清理误删要素**：
   - `TOP_ZONE=0.11` 小字号规则会把图顶部面板标签（y≈80–90pt）删掉，导致 `2.1.9` 图顶被裁；拆出 `TOP_HARD_ZONE=0.075` 后修复；
   - PNAS 页脚在 93% 左右，旧 `BOTTOM_ZONE=0.94` 抓不到，拆出 `BOTTOM_ZONE=0.925` 与 `BOTTOM_HARD_ZONE=0.94` 后修复；
   - 重复签名规则会误删与后面短标题页眉同名的首页大标题（PNAS），加 `size < body×1.25` 条件后修复。
7. **标题识别**：
   - 被 OCR 拆成多段的标题 vs 期刊刊头：评分时合并续行（尺寸、紧贴间隙条件）；
   - 作者行 OCR 行高反超标题：加作者块惩罚（修复 `2.1.7`）；
   - `Check for`/`updates` 徽章残片插在标题两行之间导致续行合并不上：加入 `_BADGE_FRAGMENTS` 过滤。
8. **图注与图内标签粘连**：`Time (day)` 等轴标签和图注并入同一段，`is_caption` 不命中；在 `build_units` 中加入“行以图注开头则强制另起段”，并在 `figures.py` 中支持从对齐行切掉右侧续接段落的前导短标签（修复 `2.1.9` 第 13 页 Extended Data Fig. 1）。
9. **跨栏图注续接漏判**：`2.1.8` 第 8 页续接段以 `b,` 开头且上段以句号结束，改为支持面板编号开头（`b,`/`(b)`/`b)`）。
10. **表格误判**：`find_tables` 会把参考文献、跨行跨列表格误判并输出错乱 GFM/HTML；加严校验后 `2.1.1` 从接受 3 个错乱表 → 全部拒绝并警告（5 个疑似区域）。
11. **标题被当成参考文献后的普通正文**：`in_refs` 全局生效会影响参考文献后的章节；加入退出参考文献模式的条件。
12. **GUI 完成事件 `NameError`**：`handle_event` 用了 `start()` 的局部变量 `output_root`，改为读取 `output_var.get()`；之后用 autostart 冒烟测试验证可成功产出文件。
13. **单字 OCR 标题误报**（`China`、`Beijing` 等图内标签变成 `##`）：无编号小标题启发式排除英文单词。

### 6. 性能与批量实测记录（供后续优化参考）

- 数字页：`2.1.1`（23 页）约 8 秒；`2.1.2`（11 页）约 2 秒（其中表格检测占不少时间）。
- OCR 单进程实测：
  - `2.1.11`（9 页）61 秒（首次 62 秒）；
  - `2.1.7`（18 页）约 100–106 秒；
  - `2.1.9`（23 页）约 101–107 秒；
  - `2.1.3`（11 页）约 90 秒；
  - 图多/矢量复杂的页面耗时更高，整体约 4~9 秒/页；RapidOCR 首次初始化在冷启动时另需数秒到二十几秒。
- **并发教训**：为缩短 15 篇批量时间，后期同时开了 5 个 OCR 进程（24 逻辑核未限制 ONNX 线程），出现严重线程争用：单进程 61 秒的 `2.1.11` 在 5 进程并发下耗时 359 秒，`2.1.14` 耗时 481 秒。下次做并发批处理时应给每个进程限制线程（如 `OMP_NUM_THREADS=4`、ONNX `intra_op_num_threads` 或 `ProcessPoolExecutor(max_workers=2~3)`），否则可能比串行更慢。
- 最终 15 篇 `output\` 的汇总（标题均为修复后结果；`2.1.7` 在修复作者惩罚后单独重跑）：
  - 共 221 页（数字页 34 页，OCR 页 187 页），图片 122 张（数字页嵌入图 13 + OCR 截图 109）。

---

## 四、最终样例结果（`sample\` → `output\`）

| 文件 | 页数 | 处理方式 | 图片 | 疑似公式 | 备注 |
|---|---:|---|---:|---:|---|
| 2.1.1 | 23 | 文本层 | 9 | 0 | 5 个疑似表格区域被拒绝并保留为正文；水印/刊头/模板文字已清理 |
| 2.1.2 | 11 | 文本层 | 4 | 1 | 标题、Summary/Research in context/Introduction/Methods/Results/Discussion 层级正常 |
| 2.1.3 | 11 | OCR | 10 | 4 | 标题续行已合并；作者名在上标处有碎片；少量图内标签残留在正文 |
| 2.1.4 | 16 | OCR | 11 | 79 | 标题已修复；公式误报很多（79 处），需核对 |
| 2.1.5 | 18 | OCR | 9 | 7 | 小标题/图内碎片偏多（headings 67） |
| 2.1.6 | 16 | OCR | 11 | 18 | 公式疑似 18 处 |
| 2.1.7 | 18 | OCR | 6 | 3 | 标题已修复（不再误选作者块）；残留小标题偏多（约 80），需核对 |
| 2.1.8 | 18 | OCR | 7 | 0 | headings 79，残留图/表标签较多；末页含出版社 Reporting Summary 表单 |
| 2.1.9 | 23 | OCR | 14 | 1 | 截取 14 处图/表（含 Extended Data Fig. 1–8、Table 1/2）；仍有少量 `Azores (Portugal)` 等图内标签残留；标题为 OCR 拼写 `summerof2022` |
| 2.1.10 | 13 | OCR | 5 | 0 | 标题、正文较干净；末尾 Reporting Summary 表单保留为文本 |
| 2.1.11 | 9 | OCR | 4 | 8 | PNAS 版式；页眉页脚已清理、标题正确；公式、`SCIENCE` 边栏等被判成小标题 |
| 2.1.12 | 11 | OCR | 0 | 1 | 未命中图表标题，未截取到图片，只输出文字（待优化） |
| 2.1.13 | 12 | OCR | 8 | 2 | 正常 |
| 2.1.14 | 9 | OCR | 11 | 25 | 公式疑似 25 处；其他正常 |
| 2.1.15 | 13 | OCR | 13 | 7 | 正常 |

> 注：各篇 `meta.json` 的 `warnings` 是逐篇的实际提示来源；上表“正常”仅指未发现明显结构错误，扫描页 OCR 文本仍可能有错字/空格缺失，建议抽查。

---

## 五、交付物与验证状态

- **代码**：`pdfmd\` 12 个 Python 文件，约 3,400 行；`tests\` 5 个测试文件。
- **测试**：`Ran 34 tests ... OK`（最终清理后重新运行通过）。
  ```bat
  cd E:\1215pdf-md
  .venv\Scripts\python.exe -m unittest discover -s tests -v
  ```
- **样例转换**：15/15 篇成功，0 失败；`output\<名>\<名>.md`、`images\`、`meta.json` 齐全。
- **GUI**：`PDFMD_GUI_AUTOSTART` + `PDFMD_GUI_AUTOCLOSE_MS` 冒烟测试通过（窗口构建、后台转换、事件轮询、输出落盘）；**尚未做完整的人工交互走查**（文件选择对话框、拖拽、取消按钮的视觉/交互体验可下次补测）。
- **命令行包装**：`.\pdfmd.bat --version` 输出 `pdfmd 1.0.0`；`.\pdfmd.bat sample\2.1.2.pdf -o ...` 验证通过。
- **未做/未验证**：
  - 未安装 `tkinterdnd2`（拖拽未启用，选择文件/文件夹正常）；
  - 未做 Python 包发布、未打 exe、未初始化 git 仓库；
  - 未对全部 15 篇做“当前最终代码版本”的完整一致性重跑：`2.1.1/2.1.2/2.1.3/2.1.4/2.1.7` 在各自缺陷修复后已重新生成，其余篇目是当时最新代码生成的且事后核对过标题与结构；若需要严格可复现，重新执行一次 `python -m pdfmd sample -o output --overwrite` 即可（串行约 20 分钟）。

---

## 六、常用命令（下次继续时）

```bat
cd E:\1215pdf-md

:: 桌面界面
启动工具.bat
:: 或
.venv\Scripts\python.exe -m pdfmd gui

:: 单篇 / 批量
.venv\Scripts\python.exe -m pdfmd sample\2.1.9.pdf -o output --overwrite
.venv\Scripts\python.exe -m pdfmd sample -o output --recursive
.venv\Scripts\python.exe -m pdfmd sample\2.1.2.pdf --no-ocr --no-tables --max-pages 2

:: 测试
.venv\Scripts\python.exe -m unittest discover -s tests -v

:: 重建环境（仅当 .venv 被删时）
python -m pip install uv -i https://pypi.tuna.tsinghua.edu.cn/simple
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -i https://pypi.tuna.tsinghua.edu.cn/simple pymupdf rapidocr onnxruntime
```

- 若在 PowerShell 中调用批处理，写 `.\pdfmd.bat`。
- 单独调试某页/某篇时可用 `--max-pages N`、`--ocr-engine tesseract`、`--no-tables`、`--quiet`。
- 调试 GUI 自动化：设置环境变量 `PDFMD_GUI_AUTOSTART=...`、`PDFMD_GUI_AUTOCLOSE_MS=...`。

---

## 七、已知限制（下次优化的出发点）

### A. 扫描页 OCR 残留与标题噪声

- **图内碎片残留**：并非所有图表都能被“标题锚点 + 墨迹空白带”命中，残留的图内文字可能被 OCR 小标题规则升级为 `##/###`（如 `2.1.8`、`2.1.7`、`2.1.5` 的 headings 数量偏高；`2.1.11` 的 `CHIRTSdaily Tmax = ...`、`87 - Tmax`、`Index = ...`、`SCIENCE`；`2.1.9` 的 `Azores (Portugal)`、`C(ans aaen)`）。
- **`2.1.12` 截取 0 处**：需要检查其图注 OCR 文本是否未匹配 `is_caption`，或图注在图下方但上界判断/文字分类有问题。
- **Reporting Summary 表单页**：Nature 系论文末尾的出版社表单（`nature portfolio` / `Reporting Summary`）目前会被 OCR 成很多小标题和正文，可考虑识别后跳过/折叠或标为附录。
- **OCR 空格/拼写**：如 `summerof2022`、`frequencyandintensity`、上标与作者名混排（`2.1.3` 作者碎片）。可研究 RapidOCR 的 `return_word_box`、简单英文词典/正则修补或可选 LLM 修订。
- **图注续接边界情况**：右侧续接段以大写字母开头（且上一段已以句号结束、没有 `b,` / `(b)` 标记）仍不会被合并；图注在上、图在下或图无标题的情况未覆盖。
- **多栏表/跨页表**：OCR 页面表格是整块截图，不解析单元格；数字页复杂表目前倾向放弃（见 A/B）。

### B. 数字文本层 PDF

- **公式不转 LaTeX**：仅保留原文并提示；`2.1.4` 等 OCR 页的公式启发式误报多（79/25/18 处），数字页样本反而少数。
- **表格**：`find_tables` 对合并单元格/多行单元格不可靠；`2.1.1` 输出中 `tables=0`、警告 5 个“疑似表格未还原”。表格作为正文时读序可能不理想（列交错）。
- **矢量图**：未以位图嵌入的图形不会导出（`meta.json` 对绘图指令多的数字页有警告；样例数字页未明显触发）。
- **`2.1.1` 的 “A R T I C L E I N F O / A B S T R A C T” 空格大写标题**：保留为普通正文/普通行，未做拼接规范化。
- 数字页署名/关键词等前置信息仍以普通段落输出，未结构化进 YAML。

### C. 其他

- 仅支持未加密 PDF；加密文件直接报错。
- 扫描页速度受 CPU 影响；并发需限制每进程线程（见性能记录）。
- GUI 拖拽需另装 `tkinterdnd2`；GUI 取消只在当前论文完成后生效；GUI 文件夹批量不递归子文件夹。
- 许可提示：PyMuPDF 为 AGPL-3.0，RapidOCR 为 Apache-2.0，onnxruntime 为 MIT，Tesseract 为 Apache-2.0；个人/内部使用无碍，对外分发或商用前需再评估 PyMuPDF 许可。

---

## 八、建议的下一步优化顺序（Backlog）

按“投入产出比”排序，供下次直接挑：

1. **降低 OCR 小标题误报 + 清理残留图内碎片**
   - 对 OCR 无编号小标题启发式加更多约束（例如要求后续/前一段落是正文样段落、不是短行连续堆叠；排除含 `=`/`-`/数字比例高的行；对全大写单词/单行短标签降权）；
   - 把“待截取图区域”的空白带分析扩展到更细粒度（图无标题、图注跨栏的另一侧等），或允许二次扫描未被截取区域；
   - 在 `figures.py` 中对“找到 caption 但截取失败/未命中”的页面写明确 metadata 警告，据此定位 `2.1.12` 等问题；
   - 对 Nature Reporting Summary 页做模板识别（页面含 `Reporting Summary` / `nature portfolio` 且多复选框）→ 可标记 `skip` 或整页截图。
2. **修复公式疑似误报**
   - 当前 `looks_like_formula` 对 OCR 表格/数字密集段落太宽松；可要求段落宽度/居中、字符组成（`=` 两侧 token 特征）、排除整段含多个自然语言停用词或大量逗号/货币单位的情况；或只在数字页启用，OCR 页改为按“段内有等号且无完整句子”更保守统计。
3. **提高 OCR 图注/图表截取覆盖率**
   - 重点排查 `2.1.12`（0 截取）、`2.1.8`（多页表格/大批图）和 `2.1.7`；
   - 支持“图注在上方、图在下方”的图（当前表按向下、图按向上）；
   - 支持多栏并排的多张图各自有独立标题（按标题 x 范围限定单栏窗口，而非合并为通栏）。
4. **表格能力增强**
   - 数字页：尝试 `camelot`/`pdfplumber` 或对不可靠表格保留为图片区域截图（复用 `render_clip`），而不是只退化为正文；
   - OCR 页：可选的表格单元格 OCR 重建（成本较高，非轻量目标，可先不做）。
5. **大幅提升 OCR 文本干净度（可选、非轻量核心）**
   - 接入可选可插拔后端：例如本地重度引擎或 LLM 仅修订“疑似公式/低置信度行/缺空格”；保持默认关闭、离线、零费用；接口可放在 `ocr.py` / `pipeline.py` 的可选后处理步骤。
6. **前端与交互**
   - 安装 `tkinterdnd2` 启用拖拽；GUI 增加“递归子文件夹”选项、取消立即中断（当前论文内检查标志）、显示当前页进度；
   - 可选打包为独立 exe（如 PyInstaller，需把 `.venv`、rapidocr 模型一并考虑）。
7. **质量与可复现**
   - 把 15 篇样例的 `meta.json` 关键指标（标题、页数、图片数、headings 数、warnings）固化为回归快照测试（可选），防止后续调参回归；
   - 清理未使用的导入/死代码；把 `README.md` 的样例表格与 `output\` 当前结果保持一致。
8. **速度**
   - OCR 页级缓存（同一 PDF 重跑跳过已识别页）；
   - 受控并发：每进程限制 ONNX 线程或用少量 worker 的进程池，实测对比串行耗时。

---

## 九、给下次会话的最短上下文摘要

- 用户要的是**轻量、本地、离线、免费**的 PDF 论文 → Markdown 小工具，要求**桌面界面 + 命令行**，要覆盖英文双栏、英文单栏、中文论文和**扫描版 PDF**；明确不选 MinerU/PyTorch 重型方案，但同意加轻量 OCR（RapidOCR）。
- 已在 `E:\1215pdf-md` 完成 `pdfmd` 包、`.venv`（Python 3.12 + PyMuPDF 2.2 + RapidOCR 3.10.1 + onnxruntime）、`启动工具.bat`、`pdfmd.bat`、`README.md`、34 项测试、15 篇样例输出 `output\`。
- 关键入口：`pdfmd/pipeline.py:convert_pdf`（主流程）、`pdfmd/figures.py:capture_ocr_page_figures`（OCR 图/表截取）、`pdfmd/structure.py:extract_title/classify_units`（标题/章节）、`pdfmd/layout.py:xy_cut/build_units`（版面/段落）、`pdfmd/extract.py:detect_tables`（表格校验）。
- 当前最高价值的优化点：OCR 残留碎片/小标题误报、`2.1.12` 无图表截取、公式疑似误报、扫描页速度与并发线程控制；若想突破公式/复杂扫描件质量上限，再做可选的重型/LLM 后端，而不是把它们塞进默认轻量流程。
