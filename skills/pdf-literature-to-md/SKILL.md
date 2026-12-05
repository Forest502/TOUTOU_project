---
name: pdf-literature-to-md
description: 把本地 PDF 文献（论文与电子书，含文本型与扫描型、中英文）批量转换为 AI 易读的 Markdown，并完成页眉清理、段落合并、首页元信息归集三步后处理，另含按需取图工具。当用户要求把一批 PDF/参考文献转成 Markdown、重建文献 md 库、批量 MinerU 解析、核对转换齐全性，或需要从已转换文献导出图片时使用。
---

# PDF 文献转 Markdown 管线

用 MinerU 4.2.3 **basic 档**解析 PDF，再依次执行三个保守的后处理脚本，输出纯文本、结构清晰、可被 AI 稳定检索的 Markdown。质量优先于速度，但**绝不允许把电脑压到内存极限**。

**参考配置：物理内存 16GB、无独立显卡、Windows。下文所有并发与分块参数都按这条设定，配置更高时可适度放宽。**

## 环境（用环境变量或命令行参数指定）

- `MINERU_HOME`：MinerU 主目录，未设置时默认 `~/.mineru`
- `MODELSCOPE_CACHE`：模型缓存目录，未设置时默认 `~/.modelscope`
- `PDF2MD_TMP`：临时工作目录，未设置时默认系统临时目录下的 `pdf2md`
- `PDF2MD_SRC` / `PDF2MD_DST`：源 PDF 目录与输出 md 目录，也可用 `--src` / `--dst` 直接传入
- 解释器：装了 `mineru` 的那个 Python（能跑通 `python -m mineru.parser.api_server` 即可）

运行前需启动两个服务（缺一不可）：

1. 文档库 doclib（端口 15980）：`mineru server start`
2. 解析服务器 parse-server（端口 16580，后台运行）：
   `python -m mineru.parser.api_server --host 127.0.0.1 --port 16580 --tier basic --concurrency 1`

用 `mineru server status` 确认 doclib 与 parse-server 均健康。解析服务器刚启动时 doclib 需要一次健康探测（缓存最长约 30 秒）才会把它标记为健康，因此提交解析前要留出沉降等待（脚本默认 25 秒，可用 `--settle` 调整），否则会误报 not ready。

## 固定处理管线（顺序不可调换）

1. **MinerU 解析**：`mineru parse <pdf> --tier basic --pages all -f markdown -o <file.md>`。必须带 `--pages all`，否则只解析前 10 页；`-o` 给完整 `.md` 路径。
2. **页眉清理** `clean_headers.py`：删除每页顶部/底部跨页重复的页眉、页脚、页码、URL/DOI、期刊刊头、独立罗马数字等短块。
3. **段落合并** `merge_paragraphs.py`：接合同页及跨页接缝处被多余断开的句子；页码标记以 HTML 注释保留。
4. **首页元信息归集** `relocate_frontmatter.py`：把第 1 页作者单位、作者贡献、收稿/出版日期、资助、许可等剪切到带标记容器，置于关键词之后、正文之前；无锚点则原样跳过。

## 输出与质量要求

- 保留原文献文件名（仅扩展名改为 `.md`），子文件夹结构与源目录**完全镜像**。
- 图片只保留占位符 `![Image block](doc:.../page:P/block:B)` 与图注，不提取实体图片；公式用 LaTeX；表格保留 HTML 结构与合并单元格。
- 每页保留 `<!-- page N of M -->` 标记，页码引用不丢失。
- 所有审计文件集中在目标目录 `_reports/` 下，不得混入镜像树。
- 后处理规则均为保守策略：标题、图片、表格、公式、脚注、HTML、关键词行、作者单位一律保护，禁止跨保护块合并或删除。

## 内存与负载约束（16GB 机器，强制）

这一节是硬性安全边界，任何情况下不得突破；宁可慢、宁可分批、宁可不做，也不让机器进入内存极限。

1. **常驻内存预估**：MinerU 整套栈的私有提交约 14.5GB（parse-server 约 5.6GB + doclib 约 4.75GB + 若干常驻 worker 各约 0.8GB），已接近 16GB 物理内存。因此：
   - 解析服务器并发固定为 1，**不得提高**。
   - 处理窗口 `MINERU_PROCESSING_WINDOW_SIZE` 常规批量用 16，不要用默认 64。
   - 每处理 6 个文件必须重启一次 parse-server（`--restart-every 6`），把累积的私有提交释放掉，不要连续长时间跑。
2. **开工前与运行中的内存检查**：脚本提供 `--min-free-mb`（默认 1200）。每次启动解析服务器前检查可用物理内存，低于阈值就先等待回落（最多约 10 分钟），仍不达标则中止并报告，不得硬扛。
3. **页数与体积分级处理**：
   - ≤ 180 页且非扫描件：走常规 `batch_convert.py` 串行批量。
   - **> 180 页、或整书类大部头（教材、报告、专著）、或扫描型大文件：必须先停下来向用户确认“这本书是否真的需要处理”**，说明页数、体积和预计耗时。未确认不得开跑。
   - 用户确认确需处理后，必须用 `convert_large_book.py` 分块（默认 40 页/块，必要时降到 20 页），逐块重启解析服务器，保证内存逐块隔离；**严禁整书一次解析**（252/542/3068 页整书解析在 16GB 无独显机器上必然 OOM）。
4. **内存红线（自动中断条件）**：解析期间每 5 秒采样可用物理内存与提交量，出现下列任一情况，立即终止当前解析、关闭解析服务器、保留已完成产物与 md、向用户汇报，不删除任何已生成文件：
   - 可用物理内存连续 60 秒低于 350MB；
   - 提交量达到提交上限的 90%；
   - 解析输出出现 `Unable to allocate ... MiB`。
   单纯物理占用率高（90% 以上）**不构成中断条件**——MinerU 栈常驻约 10GB、依赖页面文件工作，占用高属正常工况；按“占用超 95% 即中断”会在正常解析中途误杀任务。脚本已内置该检查（`MEM_FLOOR_MB=350`、`MEM_FLOOR_HOLD=60`）。
5. **无响应判定（看门狗）**：不得以“命令行静默 5 分钟”作为中断依据。`batch_convert.py` 与 `convert_large_book.py` 在解析期间捕获子进程输出，单篇 105 页即静默约 3 分钟，176 页整跑可静默 8–12 分钟，按固定 5 分钟中断必然误杀。脚本等待期间每 30 秒输出一行心跳（`[heartbeat] ... | 已运行 Ns | 可用内存 N MB`），判死条件是：**连续 180 秒无心跳，且解析进程 CPU 时间不再增长**——满足才判卡死、停服务、汇报，保留已完成产物。单篇/单块的上限仍由 `--parse-wait`（批量默认 7200s、分块 3600s）控制，不得用固定 5 分钟兜底。
6. **不要在极限状态下持续工作**：若观察到可用内存长期低于 1.5GB、磁盘换页明显、或系统响应变慢，主动降载（减少窗口、缩短单批文件数）或暂停，向用户说明后再继续。

## 磁盘与临时文件边界（强制）

- 读写限定在三类位置：程序与模型目录（`MINERU_HOME`、`MODELSCOPE_CACHE`）、`PDF2MD_TMP` 指定的临时工作目录、源/目标文献目录。
- 临时目录显式指向非系统盘或独立目录，不依赖系统默认 `%TEMP%`；系统盘空间紧张时尤其如此。
- 不删除、不移动任何不是本管线产出的文件。清理只允许针对自己创建的 `pdf2md` 临时目录与目标输出目录下的 `_reports` 中间件。
- 涉及系统盘、启动项、系统目录、注册表的操作一律不做，如需处理必须交由用户本人确认后手动执行。

## 批量执行

用 `scripts/batch_convert.py`，串行处理并自动跳过已完成文件（可断点续跑）：

```powershell
python scripts/batch_convert.py --dst "F:\...\设计参考文献md版本（豆包1201处理）"            # 全量
python scripts/batch_convert.py --dst ... --prefix "第一轮（英文）\2.1参考文献"              # 按前缀
python scripts/batch_convert.py --dst ... --only "相对路径\x.pdf"                          # 单文件
python scripts/batch_convert.py --dst ... --check-only                                     # 只做齐全性核对
```

受管批量推荐参数：`--manage-server --restart-every 6 --window 16 --settle 25 --min-free-mb 1200`。

- 每个文件的阶段审计写入 `_reports/<相对路径>.(header|merge|frontmatter).json`，页眉另含 `.audit.md`。
- 运行清单 `_reports/batch_manifest.jsonl` 逐文件记录 ok/skip/fail 与错误信息；汇总写入 `_reports/completeness.json`。
- 失败文件不影响后续，修正后重跑即可自动续接；全部结束后核对“PDF 总数 = 已生成数”，缺失、空文件、孤儿 md 均须为 0。

## 大书分块

```powershell
python scripts/convert_large_book.py <pdf> --final "<输出.md>" --report-base "<审计前缀>" --chunk 40 --parse-wait 3600
```

按页区间切分、逐块解析后拼接；每块独立启动并关闭解析服务器以隔离内存。确认页数与内存余量后再决定 `--chunk`（40 或 20）。运行前需 doclib 已启动。

## 按需取图

需要图内精确数值或空间分布时，用 `scripts/extract_figures.py` 导出 PNG 交多模态模型，主库仍保持纯文本：

```powershell
python extract_figures.py <pdf> --page 4                      # 整页
python extract_figures.py <pdf> --md <文献.md> --block "page:4/block:2"  # 按块精确裁剪
python extract_figures.py <pdf> --md <文献.md> --figure "Fig. 1"        # 按图号定位图注页
```

默认 200 DPI，输出到 `--outdir`（放在 F 或 D 盘）。按图号模式优先匹配行首图注，已排除正文内的图号引用。

## 工作守则

- 严格按本管线与脚本既有参数执行，不自行新增激进规则；需要调整规则时先出样本、经确认再改脚本。
- 串行执行，不提高 parse-server 并发；优先保证机器可正常使用，其次才是吞吐量。
- 大部头先确认有没有必要处理，确认了才分块做。
- 任何阶段产出异常（空文件、块缺失、服务不健康、内存告警）立即停下并报告，不带着问题继续批量。