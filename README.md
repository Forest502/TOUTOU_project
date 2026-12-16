# TOUTOU_project · Agent Skills

个人 Agent Skills 集合。每个 skill 一个目录，放在 `skills/` 下，各含 SKILL.md（给 AI 读的路由定义）、README.md（给人读的用法）、CHANGELOG.md 与 scripts/。

## 索引

| 目录 | 功能 | 适用场景 | 依赖 | 状态 |
|---|---|---|---|---|
| [skills/pdf-literature-to-md](skills/pdf-literature-to-md/README.md) | 批量 PDF 转 AI 易读 Markdown（MinerU 解析 + 页眉清理 + 段落合并 + 首页元信息归集） | 重建文献 md 库、批量解析论文与电子书、扫描件分块转换 | MinerU 4.x、Python 3.10+、Windows | 稳定 v3 |
| [skills/pdf-paper-to-md-lite](skills/pdf-paper-to-md-lite/README.md) | 轻量本地 PDF 论文转 Markdown（PyMuPDF + 规则 + RapidOCR 轻量 OCR + 图表截图 + 桌面界面/命令行） | 无 GPU 或不想部署重型模型时快速转论文、扫描页 OCR、批量转换、论文不外传 | PyMuPDF、RapidOCR + onnxruntime（可选 Tesseract）、Python 3.10+（推荐 3.12）、Windows | v1 |

## 目录规范

- 一个 skill 一个目录，命名用「动词 + 对象」的英文 kebab-case，例如 `pdf-literature-to-md`、`paper-to-onepager`；不要用 `skill`、`tool`、`helper` 这类泛词。
- 每个目录内必须且只有一份 `SKILL.md`，其 frontmatter 的 `description` 写**什么时候该用**，这是 agent 决定加载与否的依据。
- `README.md` 面向人：用途、依赖、快速开始、参数说明、已知边界。
- `CHANGELOG.md` 按 skill 独立记录版本，不打仓库级 tag，避免改一个 skill 却牵动整仓版本号。
- `scripts/` 只放可执行脚本，不放模型、PDF、转换产物与临时文件。
- 每个目录自成一体：把整个目录拷进 `~/.claude/skills/` 或项目的 skills 目录即可使用，不依赖仓库其他 skill。

## 维护约定

- 提交信息按 skill 加 scope：`feat(pdf-literature-to-md): 增加页标记注入`，便于 `git log` 按 skill 过滤。
- 个人维护走 `main` 单线，不为单个 skill 开分支。
- 新增 skill 时，先在本文件索引表加一行，再建目录，保证首页永远是全景。

## 许可

各 skill 的许可状态见其目录内 README 末尾。未声明许可证的默认保留所有权利，如需复用请先联系作者。
