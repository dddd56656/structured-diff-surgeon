# structured-diff-surgeon

> **超长文档 / JSON / Markdown / SQL DDL 语义 Diff 与清洗外科医生**  
> 纯 Python 3.10+ 标准库实现 · 零外部依赖 · 零 CDN 离线交互式 HTML Diff Viewer

受「超长文本类型的 diff 清洗和非结构数据转 md」实践启发，解决真实工程中长 PDF/OCR/导出文档噪音泛滥、普通行级 `git diff` 无法识别章节移动与表格单元格变更、JSON 键顺序噪音淹没破坏性变更、SQL DDL 变更缺少迁移风险预警等痛点。

## 核心能力

| 模块 | 文件 | 能力亮点 |
| --- | --- | --- |
| 长文档清洗 | `diffsurgeon/cleaners.py` | 自动识别并剥离 **页眉页脚、页码（中英文）、导出时间戳、ANSI 转义码、断词连字符、重复样板/免责声明、多余空行**，保护围栏代码块，精确统计移除行数与压缩率 |
| Markdown 语义 Diff | `diffsurgeon/md_diff.py` | 基于标题树 + LIS 最长递增子序列精准识别 **`MOVED` / `MOVED_MODIFIED` / `MODIFIED` / `ADDED` / `REMOVED`**；保留围栏的代码块 unified diff；按首列键对齐的 **单元格级表格 Diff**（新增/删除列与行）；支持 `--clean` 预清洗 |
| JSON 结构化 Diff | `diffsurgeon/json_diff.py` | RFC 6902 路径（正确转义 `~` / `/`）；**键顺序无关**、**数值容差（`abs_tol` / `rel_tol`）**、布尔与整数严格区分；数组支持按 `id`（可自定义 `--id-keys`）对齐并识别重排；自动标记删键/类型变更等 **`BREAKING`** 风险 |
| SQL DDL Schema Diff | `diffsurgeon/sql_diff.py` | 纯 Python 词法分析器（处理注释、单引号转义、双引号/反引号/方括号标识符）；解析 `CREATE TABLE`、`PRIMARY KEY`、`UNIQUE`、`DEFAULT`、`CREATE INDEX`；识别删表/删列、收紧 `NOT NULL`、类型收窄、新增无默认值必填列等 **`BREAKING`** 变更，并生成 expand-and-contract **安全迁移 SQL** |
| 报告与交互式查看器 | `diffsurgeon/reporter.py` | 输出简洁 **Markdown PR 摘要** + **零 CDN 单文件交互式并排 HTML Diff Viewer**（内联 SVG 统计条、红/黄/绿/蓝/紫徽章、折叠未变更开关、实时搜索、暗/亮主题切换、严格 HTML `esc()` 防 XSS） |

## 快速开始

无需安装任何第三方依赖，直接使用 Python 3.10+ 运行：

```bash
# 运行内置全功能 Demo（生成清洗前后对比、MD/JSON/SQL 语义 Diff、迁移 SQL、Markdown 摘要与交互式 HTML）
python -m diffsurgeon demo --out-dir demo_out
```

也可本地可编辑安装以注册 `diffsurgeon` 命令：

```bash
pip install --no-build-isolation --no-deps -e .
diffsurgeon --help
```

## CLI 用法

```bash
# 1. 清洗超长噪声文档
python -m diffsurgeon clean noisy.txt -o cleaned.txt --md clean.md --html clean.html --json clean.json

# 2. Markdown 语义 Diff（可选 --clean 先清洗双边文档）
python -m diffsurgeon diff-md old.md new.md --clean --md pr.md --html md_diff.html --fail-on-changes

# 3. JSON 结构化 Diff（RFC 6902 + 数值容差 + id 对齐 + 破坏性变更门禁）
python -m diffsurgeon diff-json api_v1.json api_v2.json --abs-tol 1e-5 --id-keys id --md json.md --html json_diff.html --fail-on-breaking

# 4. SQL DDL Schema Diff（生成安全迁移脚本）
python -m diffsurgeon diff-sql schema_v1.sql schema_v2.sql --migration-out migration.sql --md sql.md --html sql_diff.html --fail-on-breaking
```

### 退出码约定

- `0`：执行成功（未触发阻塞条件）
- `1`：`--fail-on-breaking` 检测到破坏性变更，或 `--fail-on-changes` 检测到语义变化
- `2`：参数错误、文件不存在或 JSON 解析失败

## Python API 示例

```python
from diffsurgeon import clean_document, diff_markdown, diff_json, diff_sql_ddl
from diffsurgeon.reporter import render_combined_html

cleaned = clean_document(raw_doc)
md_report = diff_markdown(old_md, new_md, pre_clean=True)
json_report = diff_json(old_obj, new_obj, abs_tol=1e-5, id_keys=("id",))
sql_report = diff_sql_ddl(old_sql, new_sql)

html_doc = render_combined_html(
    clean_report=cleaned,
    md_report=md_report,
    json_report=json_report,
    sql_report=sql_report,
)
```

## 安全与零依赖设计

- **纯标准库**：仅使用 Python 内置模块（`re`, `difflib`, `json`, `html`, `argparse`, `dataclasses`, `hashlib`, `math`, `pathlib` 等）。
- **零 CDN / 离线可用**：生成的 HTML 不含任何外部 `http(s)` 脚本、样式表、字体或图片链接。
- **防 XSS**：所有 HTML 插值均经 `html.escape(..., quote=True)` 转义，前端 JS 内置 `esc()` 且不拼接原始 `innerHTML`。

## 测试

```bash
python -m unittest discover -s tests -v
```

`tests/test_diffsurgeon.py` 同时兼容 `pytest` 与标准库 `unittest`。

## License

MIT © 2026 苏炜炜
