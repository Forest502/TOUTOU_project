---
name: pdf-paper-to-md-lite
description: 轻量、本地、离线地把 PDF 论文（中英文，含文本层与扫描/轮廓页）转换为 Markdown，纯 CPU 运行，不依赖 PyTorch、MinerU 或在线服务；提供命令行与桌面界面，自动处理双栏阅读顺序、页眉页脚、图表截图与质量报告。当用户要快速把单篇或一批论文 PDF 转成 md、机器无 GPU 或不想部署重型模型、要求论文不外传，或需要维护/扩展这套轻量转换工具时使用；不适用于必须把公式精转为 LaTeX 或专业电子书排版的场景。
---

# PDF 论文转 Markdown（轻量版）

用 **PyMuPDF + 规则 + RapidOCR** 将论文 PDF 转换为 Markdown：有文本层的页面直接抽取（秒级），没有文本层的页面整页渲染后做轻量 OCR。完全离线、零 API 费用，默认输出 `output/<论文名>/<论文名>.md`、`images/`、`meta.json`。

## 何时用 / 不用

- 适用：单篇或批量论文转换；无 GPU 的 Windows 机器；中英文文本层论文；无文本层的扫描/矢量轮廓页；要求论文不外传。
- 不适用：必须把公式转成 LaTeX（本工具只保留原文并统计“疑似公式”）；整书/教材的精细排版；需要 100% 准确的复杂合并单元格表格。

## 环境

- Python 3.10+（**推荐 3.12**；3.15 暂无 `onnxruntime` 轮子，装了也跑不了 RapidOCR）
- 依赖：
  - 必需：`pymupdf`（开发验证版本 2.2；1.24+ 理论可用）
  - OCR 推荐：`rapidocr` + `onnxruntime`（ONNX CPU，内置中英模型约 31 MB，随包分发，无需联网下载）
  - 图形界面：`tkinter`（Windows 官方 Python 自带）；拖拽可选 `tkinterdnd2`
  - 备选 OCR：系统 Tesseract（自动在 PATH 与常见安装路径查找；未装 `chi_sim` 时中文识别差）
- 安装示例（国内镜像）：

  ```
  python -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple pymupdf rapidocr onnxruntime
  ```

- 许可提醒：PyMuPDF 为 AGPL-3.0，对外分发/商用前需评估；RapidOCR 为 Apache-2.0，onnxruntime 为 MIT，Tesseract 为 Apache-2.0。

## 快速开始

以下命令均在**本 skill 目录**下执行（`scripts/convert.py` 会自动把 `scripts/` 加入模块搜索路径）：

```bat
python scripts\convert.py paper.pdf
python scripts\convert.py papers -o output --recursive
python scripts\convert.py paper.pdf --no-ocr
python scripts\convert.py gui
```

Windows 也可用 `scripts\pdfmd.bat <参数>`（等价于 `python -m pdfmd <参数>`）或双击 `scripts\启动工具.bat` 打开桌面界面。若 skill 目录下存在 `.venv\Scripts\python.exe`，`.bat` 会优先使用它，否则使用 PATH 中的 `python`。

常用参数：

| 参数 | 默认 | 说明 |
|---|---|---|
| `-o, --output` | `output` | 输出根目录 |
| `--recursive` | 关 | 输入为文件夹时递归子文件夹 |
| `--ocr-engine` | `auto` | `auto`（RapidOCR 优先，回退 Tesseract）/ `rapidocr` / `tesseract` / `none` |
| `--no-ocr` | 关 | 禁用 OCR，无文本层页面跳过并警告 |
| `--dpi` | `200` | OCR 渲染分辨率（150 更快、250 对细小文字更稳） |
| `--no-tables` | 关 | 不做文本层表格检测（更快） |
| `--no-frontmatter` | 关 | Markdown 顶部不输出 YAML 元信息 |
| `--overwrite` | 关 | 覆盖已有结果；默认跳过已存在的 `<论文名>.md` |
| `--max-pages N` | 0（全部） | 只处理前 N 页（调试/预览） |
| `--quiet` | 关 | 只输出错误和最终汇总 |

## 固定处理流程

1. **预检**：逐页判断 `digital`（有文本层）/ `ocr`（无文本层但有图像或矢量绘图指令）/ `blank`；加密 PDF 直接报错。
2. **抽取**：
   - 数字页：`page.get_text("dict")` 保留字号/加粗/坐标；经校验的有线表格转 GFM/HTML，不可靠的放弃并保留为正文；嵌入图按区域渲染为 PNG。
   - OCR 页：整页 200 DPI 渲染 → RapidOCR（或 Tesseract TSV）→ 坐标换算回 pt；行框高度作为字号近似。
3. **文档级清理**：水印（大字号或 `CORRECTED PROOF` 等短语）、页眉页脚（跨页重复签名 + 页边小字号规则 + 页码/栏目标签/模板文字）。
4. **版面排序**：XY-cut，顺序为“干净竖切（分栏）→ 干净横切 → 软竖切兜底（允许极少数跨栏突出物）”；必须保持此顺序，否则通栏标题会被错分到右栏。
5. **段落合并**：数字页处理 PyMuPDF 同行/跨 block 续行；OCR 页按行高相对间隙、字号突变、首行缩进断段；行尾连字符、中英文间距、软连字符。
6. **结构识别**：首页标题（多行合并评分 + 作者块惩罚 + 刊头清理）、编号/常见章节/字号/加粗/OCR 无编号小标题、图表标题、参考文献模式。
7. **OCR 页图表截取**：以可识别的图/表标题为锚点，按页面灰度墨迹空白带截出图（向上，合并间隔 ≤22pt）或表（向下，≤12pt），插入截图并移除区域内的 OCR 碎片文字；跨栏图注续接（含 `b,` 面板续接与前导轴标签切分）会合并进标题段落。
8. **输出**：`md`（YAML front matter 可选）+ `images/` + `meta.json`（页数、OCR 页数、标题、段落/标题/表格/图片/疑似公式数量、OCR 平均置信度、已截取区域、警告）。

## 输出约定

- 标题 `#`；章节 `##`~`####`；图表标题为斜体段落；图片 `![alt](images/fig_pXX_N.png)`；简单表 GFM、含合并单元格的用 HTML；公式保留原始字符（不转 LaTeX）。
- OCR 页面截图命名同数字页图片 `images/fig_pXX_N.png`，alt 形如 `Fig. 1（OCR 页面截图）`。
- 默认跳过已存在的输出文件（断点续跑）；单篇失败不影响批量其他文件；重名输出目录追加 `_2`。

## 质量预期与已知限制

- 文本层论文：标题、双栏顺序、图片、模板清理较可靠；`find_tables` 对合并/多行单元格不可靠时宁可不转表。
- 扫描/轮廓页：OCR 平均置信度通常 0.98 左右，但可能有空格缺失（如 `summerof2022`）、作者上标碎片、图内标签残留并被误判为小标题；图/表截取依赖“标题 + 墨迹空白带”启发式，可能漏截（如无图注或图注未命中）或截到邻接元素。
- 公式疑似统计为启发式，可能误报较多（OCR 表格/数字段落易触发）。
- 速度：CPU OCR 约 4~9 秒/页，复杂矢量页更慢；首次加载模型需额外时间。
- **不要无节制并发**：多进程同时跑 OCR 时，若不限制 ONNX 线程会出现严重线程争用（实测 5 进程并发时单篇耗时可达串行的 5~10 倍）。并发批处理应限制线程（如 `OMP_NUM_THREADS=4`）并只开少量 worker。
- 不支持加密 PDF；报告中的警告（`meta.json.warnings`）必须如实转达给用户。
- 详细开发记录、待优化清单见 `CHAT_LOG.md`（若随仓库保留）。

## 工作守则（后续优化时遵守）

1. 保持**默认轻量、离线、零费用**：任何重型解析/LLM 修订都只能作为可选后端且默认关闭。
2. 调参必须用样例验证并跑回归：`python -m unittest discover -s tests -v`（34 项测试，全部为合成 PDF/单元场景，不依赖外部样例文件）。
3. 优先只改对应模块：标题/章节在 `pdfmd/structure.py`，版面/段落在 `pdfmd/layout.py`，OCR 图表截取在 `pdfmd/figures.py`，表格校验在 `pdfmd/extract.py`，规则常量在 `pdfmd/textutil.py`。
4. 不把 `.venv`、样例 PDF、转换产物、模型或日志提交进仓库；`output/` 已在 `.gitignore`。
5. 对用户的论文内容不做任何外部上传；不改变用户原始 PDF。

## 测试

```bat
cd skills\pdf-paper-to-md-lite
python -m unittest discover -s tests -v
```
