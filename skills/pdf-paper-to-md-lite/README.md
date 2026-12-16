# pdf-paper-to-md-lite

> 仓库索引：[TOUTOU_project](../../README.md) ｜ 版本记录：[CHANGELOG.md](CHANGELOG.md) ｜ 路由定义：[SKILL.md](SKILL.md) ｜ 开发日志：[CHAT_LOG.md](CHAT_LOG.md)

把 PDF 论文转成 Markdown 的**轻量、本地、离线**工具：不依赖 PyTorch / MinerU / 在线 API，文本层页面用 PyMuPDF 直接抽取（秒级），无文本层的扫描/轮廓页用 RapidOCR 做轻量 OCR（纯 CPU，中英文）。带命令行和 tkinter 桌面界面，自动清理页眉页脚、还原双栏顺序、导出/截取图表并生成质量报告。

与同仓库的重型方案 `pdf-literature-to-md`（MinerU 4.x）是互补关系：

| | `pdf-literature-to-md` | `pdf-paper-to-md-lite`（本技能） |
|---|---|---|
| 解析引擎 | MinerU 4.x（PyTorch，常驻内存约 14.5GB） | PyMuPDF + 规则 + RapidOCR（ONNX，纯 CPU，内存小） |
| 公式 | LaTeX | **只保留原文 + 疑似公式计数**，不转 LaTeX |
| 表格 | HTML 保留合并单元格 | 文本层表格保守校验，不可靠则保留正文并警告 |
| 图片 | 只留占位符，按需取图 | 文本层嵌入图直接导出；OCR 页图/表按标题锚点截图为 PNG |
| 适用 | 大批量、重建文献库、需要公式 LaTeX | 无 GPU/不想部署重型模型、快速转换、论文不外传 |

## 特性

- **两种页面通道**：自动识别有/无文本层页面，同一批文件可混合处理
- **双栏阅读顺序**：XY-cut（干净竖切 → 干净横切 → 软竖切兜底），处理跨栏图内标签
- **清理**：跨页重复页眉页脚、页码、期刊刊头、栏目标签、DOI/版权/通讯作者等模板文字、`CORRECTED PROOF` 水印
- **断行与中文**：英文行尾连字符合并、中文行间不插空格、中英文混排留空格、全角标点
- **结构识别**：论文标题（多行合并 + 作者块惩罚 + 刊头清理）、编号/常见章节、加粗小标题、图表标题、参考文献模式
- **OCR 页图表截取**：以 `Fig. N` / `Table N` 为锚点按灰度空白带截图为 PNG，并删除图内被 OCR 出来的坐标轴/图例/表格单元格碎片
- **质量报告**：`meta.json` 记录页数、OCR 页数、段落/标题/表格/图片/疑似公式数量、OCR 平均置信度、已截取区域与警告；Markdown 顶部可选 YAML 元信息
- **批量**：文件夹批量转换、自然排序、断点续跑（默认跳过已存在结果）、单篇失败不中断、重名目录自动加 `_2`
- **双入口**：命令行 `scripts/convert.py` / `scripts/pdfmd.bat`；桌面界面 `scripts/gui.py` / 双击 `scripts/启动工具.bat`

## 环境要求

- Windows（`.bat` 与 GUI 面向 Windows；核心 CLI 可在其他系统用 `.venv/bin/python` 运行）
- Python 3.10+，**推荐 Python 3.12**（Python 3.15 暂无 `onnxruntime` 轮子，RapidOCR 不可用）
- 必需：`pymupdf`（验证版本 2.2）
- OCR（推荐）：`rapidocr` + `onnxruntime`（RapidOCR 3.10.1 已验证，内置 PP-OCRv6 det/rec/cls 模型约 31 MB，随包分发）
- 图形界面：`tkinter`（Windows 官方 Python 自带，验证于 tkinter 8.6）
- 可选：`tkinterdnd2`（启用界面拖拽，未安装也能点选文件）；系统 Tesseract（备选 OCR，本机 5.4.0 仅 `eng`）

```powershell
# 建议在技能目录下建独立虚拟环境（不会提交进仓库）
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple pymupdf rapidocr onnxruntime
# 可选
.\.venv\Scripts\python.exe -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple tkinterdnd2
```

## 快速开始

以下命令都在本 skill 目录（`skills/pdf-paper-to-md-lite/`）下执行。

### 命令行

```powershell
# 单篇
python scripts/convert.py "D:\papers\2.1.9.pdf"

# 批量（不递归 / 递归）
python scripts/convert.py "D:\papers" -o output
python scripts/convert.py "D:\papers" -o output --recursive

# 只转前 2 页快速预览；跳过扫描页；指定 Tesseract
python scripts/convert.py "D:\papers\2.1.2.pdf" --max-pages 2
python scripts/convert.py "D:\papers\2.1.9.pdf" --no-ocr
python scripts/convert.py "D:\papers\2.1.9.pdf" --ocr-engine tesseract

# 打开桌面界面
python scripts/convert.py gui
```

Windows 下等价写法：`scripts\pdfmd.bat <参数>`；或双击 `scripts\启动工具.bat` 打开桌面界面。`.bat` 会优先使用本 skill 目录下的 `.venv\Scripts\python.exe`，不存在时使用 PATH 中的 `python`。

### 打包后的脚本入口

| 脚本 | 作用 |
|---|---|
| `scripts/convert.py` | 命令行入口（等价 `python -m pdfmd`），自动加入 `scripts/` 到模块搜索路径 |
| `scripts/gui.py` | 桌面界面入口（等价 `python -m pdfmd gui`） |
| `scripts/pdfmd.bat` | 命令行批处理包装，转发所有参数给 `python -m pdfmd` |
| `scripts/启动工具.bat` | 双击打开桌面界面（切到技能目录，默认输出到技能目录下 `output\`） |
| `scripts/pdfmd/` | 核心包，见下方“目录结构” |

### 参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `-o, --output` | `output` | 输出根目录 |
| `--recursive` | 关 | 输入为文件夹时递归查找子文件夹 |
| `--ocr-engine` | `auto` | `auto`（RapidOCR 优先，回退 Tesseract）/ `rapidocr` / `tesseract` / `none` |
| `--no-ocr` | 关 | 禁用 OCR；无文本层页面跳过并给出警告 |
| `--dpi` | `200` | OCR 渲染分辨率（150 更快，250 对细小文字更稳） |
| `--no-tables` | 关 | 不检测文本层 PDF 的表格（更快） |
| `--no-frontmatter` | 关 | Markdown 顶部不输出 YAML 元信息 |
| `--overwrite` | 关 | 覆盖已有结果；默认跳过已存在的 `<论文名>.md` |
| `--max-pages N` | 0（全部） | 只处理前 N 页（调试/预览） |
| `--quiet` | 关 | 只输出错误与最终汇总 |
| `gui`（位置参数） | — | 打开桌面界面；位置参数也可为 PDF 或文件夹 |

退出码：全部成功/跳过为 0，有失败为 1，输入路径不存在/无 PDF 为 2。

## 输出

```
output/<论文名>/
├── <论文名>.md       # 可选 YAML 元信息 + Markdown 正文
├── images/           # 导出/截取的图片（没有图片时不创建）
└── meta.json         # 机器可读质量报告
```

- Markdown：`#` 论文标题；`##`~`####` 章节；图表标题为斜体段落 `*Fig. 1. ...*`；图片 `![alt](images/fig_pXX_N.png)`；简单表 GFM、含合并单元格的 HTML；公式保持原文。
- YAML front matter（可用 `--no-frontmatter` 关闭）：`title`、`source`、`pages`、`converted_at`、`engine`、`ocr_pages`、`suspected_formulas`、`warnings`。
- `meta.json` 额外包含：`paragraphs`、`headings`、`tables`、`images`、`chars`、`formula_pages`、`references_found`、`ocr_avg_conf`、`body_font_size`、`ocr_captured_regions`、`elapsed_seconds`。
- OCR 页面的图表截图 alt 为 `Fig. 1（OCR 页面截图）` 等；数字页嵌入图就近关联图注作为 alt。

## 处理流程

```
PDF → 预检（digital / ocr / blank；加密报错）
    → 抽取（数字页 PyMuPDF；OCR 页 200 DPI 渲染 + RapidOCR/Tesseract）
    → 文档清理（水印、重复页眉页脚、页码、栏目标签、模板文字）
    → XY-cut 阅读顺序（干净竖切 → 干净横切 → 软竖切兜底）
    → 段落合并（block 续行 / OCR 行高间隙与缩进 / 中英文断行）
    → 结构识别（标题、章节、图表标题、参考文献、疑似公式）
    → OCR 页图表截取（标题锚点 + 灰度空白带；移除区域碎片）
    → 导出 md / YAML / images / meta.json
```

关键模块：

| 模块 | 职责 |
|---|---|
| `pdfmd/pipeline.py` | 主流程编排：预检 → 抽取/OCR → 清理 → 排序 → 结构 → 图表截取 → 图片导出 → 写文件 |
| `pdfmd/extract.py` | 页面分类、文本层行抽取、表格检测与保守校验、区域 PNG 渲染 |
| `pdfmd/ocr.py` | RapidOCR / Tesseract 适配、进程级引擎缓存、页面 OCR 坐标换算 |
| `pdfmd/layout.py` | XY-cut 阅读顺序（含软竖切兜底）、段落合并、行统计 |
| `pdfmd/figures.py` | OCR 页图表标题锚定、跨栏图注续接合并、灰度墨迹空白带分析、碎片清理 |
| `pdfmd/structure.py` | 正文字号估计、水印/页眉页脚/模板行清理、标题与章节识别 |
| `pdfmd/textutil.py` | 文本规范化、断行合并、页眉页脚/模板/标题/图注/公式规则与阈值常量 |
| `pdfmd/render.py` | Markdown / YAML front matter / meta.json 渲染 |
| `pdfmd/models.py` | `Line` / `ImageItem` / `TableItem` / `Paragraph` / `PageData` / `ConversionResult` |
| `pdfmd/cli.py` / `pdfmd/gui.py` | 命令行与 tkinter 界面 |

## 桌面界面

双击 `scripts\启动工具.bat`（或 `python scripts/convert.py gui`）：

1. “选择 PDF 文件…”选单篇，或“选择文件夹…”批量转换（不递归子文件夹）
2. 选项：扫描页处理（自动 OCR / 仅文本层跳过）、OCR 引擎、检测并还原表格、YAML 元信息、覆盖已有结果、输出目录
3. “开始转换”后日志框实时显示每页进度；完成后“打开输出目录”；“取消”在当前论文完成后停止

拖入文件需要另装 `tkinterdnd2`（未装时点选即可）。界面冒烟测试可设置环境变量 `PDFMD_GUI_AUTOSTART=<pdf路径>` 与 `PDFMD_GUI_AUTOCLOSE_MS=<毫秒>` 自动开始并在指定时间后关闭窗口。

## 样例验证结果（开发时使用 15 篇论文，样例不随仓库分发）

- 15/15 篇转换成功（221 页：文本层 34 页 + 无文本层 187 页）。
- 文本层 2 篇（23 页 / 11 页）：单篇约 2~9 秒；标题、双栏顺序、图片与模板清理正常。
- 无文本层 13 篇：RapidOCR 平均置信度约 0.98~0.99；单进程约 4~9 秒/页（9 页约 61 秒，18 页约 100 秒，23 页约 101~107 秒）。
- 共导出图片 122 张：文本层嵌入图 13 张 + 扫描页图表截图 109 张；其中 1 篇因未命中图表标题未导出图片。
- 回归测试：34 项全部通过（`tests/`，不依赖样例 PDF；测试内生成合成 PDF）。

## 已知限制

- **公式不转 LaTeX**：只保留原始字符，并在 `meta.json.warnings` 与 YAML 中列出疑似公式所在页面；OCR 页的数字/表格段落容易误报（开发样例中单篇最高 79 处）。
- **表格**：`find_tables` 依赖表格线与规则单元格；合并/多行单元格严重错位时会放弃转换并保留正文与警告，此时正文读序可能不理想。
- **扫描页**：可能有空格缺失（如 `summerof2022`）、作者上标碎片、图内标签残留并被误判为小标题；图/表截取是“标题 + 墨迹空白带”启发式，可能漏截（图无标题、图注在上方等）或截入相邻元素；出版社表单页（如 Reporting Summary）可能被当成正文/小标题。
- **矢量图**：文本层页面中未以位图嵌入的矢量图不会导出（`meta.json` 在绘图指令多的数字页会有警告）。
- **加密 PDF**：不支持，直接报错；需先解密。
- **并发**：多进程同时跑 OCR 且不限制 ONNX 线程会出现严重线程争用（实测 5 进程并发时单篇耗时可达串行的 5~10 倍）；后续做并行批处理请限制每进程线程数与 worker 数。
- 桌面界面的自动冒烟测试已通过，但完整人工交互走查（文件对话框、拖拽、取消按钮体验）仍待补测。

## 目录结构

```
skills/pdf-paper-to-md-lite/
├── SKILL.md              # Agent 路由定义（何时加载、如何使用、约束）
├── README.md             # 本文件
├── CHANGELOG.md          # 版本记录
├── CHAT_LOG.md           # 开发会话记录、15 篇样例结果与后续优化清单
├── scripts/
│   ├── convert.py        # 命令行入口包装
│   ├── gui.py            # 桌面界面入口包装
│   ├── pdfmd.bat         # Windows 命令行包装
│   ├── 启动工具.bat       # Windows 双击打开桌面界面
│   └── pdfmd/            # 核心 Python 包（12 个模块）
└── tests/                # 34 项 unittest（合成 PDF/单元场景）
```

## 测试

```powershell
cd skills\pdf-paper-to-md-lite
python -m unittest discover -s tests -v
```

测试文件会自动把 `scripts/` 加入 `sys.path`，不要求安装包或设置 `PYTHONPATH`。覆盖：文本清理/断行/中英混排、页眉页脚与模板规则、XY-cut 双栏/侧栏/软竖切、段落合并、标题与章节识别（含多行标题、作者块惩罚）、OCR 图/表截取与碎片清理、合成 PDF 端到端转换、跳过/覆盖、加密 PDF、无 OCR 时扫描页跳过。

## 版本

见 [CHANGELOG.md](CHANGELOG.md)，当前 v1（20261216）。

## 许可

作者未声明开源许可证。如需在他人项目中使用，请先与作者联系确认。

第三方依赖许可：PyMuPDF 为 AGPL-3.0（对外分发/商用前需评估）；RapidOCR 为 Apache-2.0；onnxruntime 为 MIT；Tesseract 为 Apache-2.0。
