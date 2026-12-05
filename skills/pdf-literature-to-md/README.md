# pdf-literature-to-md

> 仓库索引：[TOUTOU_project](../../README.md) ｜ 版本记录：[CHANGELOG.md](CHANGELOG.md) ｜ 路由定义：[SKILL.md](SKILL.md)

把一批本地 PDF 文献（论文、电子书，文本型或扫描型，中英文）批量转成 **AI 易读的 Markdown**：MinerU 负责解析，随后三步保守后处理去掉页眉页码、接合断句、归集首页元信息，输出保留页码标记与镜像目录结构的纯文本库。

MinerU 直出的 markdown 有三个问题会让 AI 检索变差：每页顶部重复的刊头与页码、被版面切碎的句子、首页作者单位/基金/收稿日期散落在正文里。这个管线专门处理这三件事，且全程不破坏标题、图片、表格、公式与脚注。

## 特性

- **三步后处理**：`clean_headers`（页眉/页脚/页码/刊头清理）→ `merge_paragraphs`（同页与跨页断句接合）→ `relocate_frontmatter`（首页元信息归集到带标记容器）
- **页标记保留**：每页 `<!-- page N of M -->`，引用时可精确定位
- **目录镜像**：输出子目录结构与源目录一致，文件名不变
- **审计可追溯**：每个文件的阶段决策写入目标目录 `_reports/`，不污染镜像树
- **断点续跑**：目标 md 已存在即跳过，失败不影响后续
- **内存安全**：内存红线自动中断 + 心跳看门狗，避免把 16GB 机器压到换页死锁
- **大书分块**：超过 180 页或整书/扫描件按区间切块，逐块重启解析服务隔离内存
- **按需取图**：需要图内数值时按页、按块或按图号导出 PNG，主库仍保持纯文本

## 环境要求

- Windows（脚本用 PowerShell 查进程、启停解析服务；改到 Linux 需替换这几处）
- Python 3.10+，已安装 MinerU 4.x 并可使用 `mineru` 命令
- 本地跑 `mineru server start`（doclib，端口 15980）与 parse-server（端口 16580）
- 参考配置：16GB 物理内存、无独立显卡。MinerU 整套栈私有提交约 14.5GB，属极限负载，并发必须为 1

三个环境变量决定运行位置，也可用命令行参数覆盖：

| 变量 | 含义 | 未设置时 |
|---|---|---|
| `MINERU_HOME` | MinerU 主目录 | `~/.mineru` |
| `MODELSCOPE_CACHE` | 模型缓存 | `~/.modelscope` |
| `PDF2MD_TMP` | 临时工作目录 | 系统临时目录下的 `pdf2md` |
| `PDF2MD_SRC` / `PDF2MD_DST` | 源 PDF 目录 / 输出 md 目录 | 无，必须用 `--src` / `--dst` 传入 |

## 快速开始

```powershell
# 1. 启动服务
mineru server start
python -m mineru.parser.api_server --host 127.0.0.1 --port 16580 --tier basic --concurrency 1

# 2. 批量转换（串行、可断点续跑）
python scripts/batch_convert.py `
  --src "D:\papers" --dst "D:\papers-md" `
  --manage-server --restart-every 6 --window 16 --settle 25 --min-free-mb 1200

# 3. 只做齐全性核对（PDF 数 = md 数、空文件、孤儿 md）
python scripts/batch_convert.py --src "D:\papers" --dst "D:\papers-md" --check-only
```

常用过滤参数：`--prefix "专题\2.1"` 按前缀、`--only "相对路径\x.pdf"` 单篇、`--exclude "某目录"` 排除、`--limit 3` 试跑。

大书分块：

```powershell
python scripts/convert_large_book.py "D:\books\big.pdf" `
  --final "D:\books-md\big.md" --report-base "D:\books-md\_reports\big" --chunk 40 --parse-wait 3600
```

按需取图：

```powershell
python scripts/extract_figures.py "D:\papers\x.pdf" --page 4
python scripts/extract_figures.py "D:\papers\x.pdf" --md "D:\papers-md\x.md" --block "page:4/block:2"
python scripts/extract_figures.py "D:\papers\x.pdf" --md "D:\papers-md\x.md" --figure "Fig. 1"
```

## 脚本

| 脚本 | 作用 |
|---|---|
| `scripts/batch_convert.py` | 串行批量转换，镜像输出、断点续跑、齐全性核对、受管解析服务与周期重启 |
| `scripts/convert_large_book.py` | 大书按页区间分块解析后拼接，逐块隔离内存 |
| `scripts/clean_headers.py` | 删除跨页重复的页眉、页脚、页码、URL/DOI、刊头与独立罗马数字 |
| `scripts/merge_paragraphs.py` | 接合同页及跨页接缝处被断开的句子，保护标题/图片/表格/公式/脚注 |
| `scripts/relocate_frontmatter.py` | 首页作者单位、基金、收稿日期等归集到标记容器；无锚点则原样跳过 |
| `scripts/extract_figures.py` | 按页、按块或按图号导出 PNG，供多模态模型读图 |

后处理均为保守策略：标题、图片、表格、公式、脚注、HTML、关键词行、作者单位一律保护，禁止跨保护块合并或删除。

## 内存约束要点

1. parse-server 并发固定 1；处理窗口 `MINERU_PROCESSING_WINDOW_SIZE` 常规用 16（默认 64 过大）
2. 每 6 个文件重启一次 parse-server，释放累积私有提交
3. 内存红线：可用物理内存连续 60 秒低于 350MB、提交量达上限 90%、或出现 `Unable to allocate` 才中断；单纯占用率高不算
4. 看门狗：等待期间每 30 秒一行心跳，连续 180 秒无心跳且 CPU 时间不增长才判卡死；不要用“静默 5 分钟”中断
5. 启动解析服务前检查可用内存（`--min-free-mb`，默认 1200），不足则等待回落

## 输出约定

- 图片只保留占位符 `![Image block](doc:.../page:P/block:B)` 与图注，不导出实体图片
- 公式用 LaTeX，表格保留 HTML 结构与合并单元格
- 每页保留 `<!-- page N of M -->`
- 审计文件集中在 `_reports/`：`batch_manifest.jsonl`、`completeness.json`、各文件的 `.header/.merge/.frontmatter.json`

## 已知边界

- 16GB 无独显属极限配置，长时间连续解析会在 Windows 内核池留下残留，跑十几篇后建议重启系统
- `relocate_frontmatter.py` 依赖正文锚点；锚点找不到时跳过该步，内容不丢，只是首页元信息留在原位
- 扫描型大文件必须先确认是否真的需要处理，再分块

## 版本

见 `版本说明.md`，当前 v3（20261203）。

## 许可

作者未声明开源许可证。如需在他人项目中使用，请先与作者联系确认。
