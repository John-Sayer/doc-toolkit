# doc-toolkit

简体中文 | [English](README.en.md)

一套“代码高于文档”的项目文档模板，加一个本地资源盘点工具。只依赖 Python 标准库，不需要联网。

## 它解决什么问题

项目变大以后，文档常出现三种毛病：

- 状态写在不同地方，互相打架；
- 决策讨论完没有落盘，过几个月重新吵一遍；
- 资料散在各个目录，找东西靠记忆。

这套东西把项目文档压到五个固定角色，再加一个代理入口指针，然后用 SQLite 给目录建一份可查询的索引。核心原则只有一句：**文档与源码、git 记录或测试冲突时，以代码为准**。文档负责解释代码，不负责覆盖代码。

## 目录

| 路径 | 用途 |
|---|---|
| `template/` | 复制到新项目的空白文档模板 |
| `tools/collect.py` | 扫描目录，重建 SQLite 索引 |
| `tools/query.py` | 按关键词、仓库、统计或 SQL 查询 |
| `tools/check_repo.py` | 发布前检查密钥、个人路径和私有词 |
| `tests/` | 在临时目录造文件，跑完整的 collect + query |
| `example/` | 可直接扫描的假项目和结论文件 |

## 文档模板

`template/` 里是六个核心文件。它们各自只回答一个问题，内容不重复：

| 文件 | 回答的问题 | 维护方式 |
|---|---|---|
| `README.md` | 这个库怎么走、东西在哪 | 结构变化时改 |
| `BACKLOG.md` | 还有什么没做 | 做完即删 |
| `DECISIONS.md` | 哪些决定不再讨论、哪些方案已废止 | 拍板后追加 |
| `STATE.generated.md` | 现在是什么状态 | 脚本覆盖，禁止手改 |
| `AGENTS.md` | 代理从哪进门 | 只做指针 |
| `CLAUDE.md` | 代理必须遵守什么 | 流程变化时改 |

`template/tasks/TEMPLATE.md` 是任务卡模板，配合 `CLAUDE.md` 的“无卡不开工”使用。

### 为什么同时有 AGENTS.md 和 CLAUDE.md

不同代理工具默认读取的入口文件名不同。`AGENTS.md` 只做指针，完整规则只在 `CLAUDE.md` 写一份。这样两个入口都能用，又不会出现两份正文互相打架。

### 怎么开始

1. 把 `template/` 里的文件复制到项目的文档目录。
2. 全文替换 `{{...}}` 占位符，尤其是源码仓库路径和分支。
3. 删掉用不到的目录和示例行，不要留空壳。
4. 先提交一次空模板；以后每次改动都能回滚。
5. 之后每次开工按 `CLAUDE.md` 的顺序读状态、决策和待办。

## 资源盘点工具

### 环境要求

- Python 3.9 或更新版本；
- SQLite 带 FTS5。官方 Python 的 Windows、macOS 安装包默认带；部分 Linux 发行版需要另装带 FTS5 的 `libsqlite3`。
- 不安装任何第三方包。

### 采集

```powershell
python tools/collect.py --root . --db inventory.db
```

带结论文件和额外排除目录：

```powershell
python tools/collect.py --root . --db inventory.db --notes notes.jsonl --exclude .venv,dist
```

采集器做这些事：

- 递归扫描 `--root`，默认跳过 `.git`、`node_modules`、`__pycache__`、`bin`、`obj`、`dist`、`build` 等目录，可用 `--exclude` 追加；
- 每个文件记录相对路径、扩展名、类型、大小、修改时间、标题和摘要；
- 文本文件在 1 MiB 以内时写入截断后的正文，供全文检索；二进制文件只记元数据；
- 发现 `.git` 就记录分支、HEAD、提交说明和未提交条数，可用 `--no-git` 关闭；
- 可选读取 JSONL 结论文件；
- **每次重建数据库**，不追加历史。要保留旧版本就换一个 `--db` 路径；
- 如果数据库文件放在被扫描目录里，会自动跳过它自己。

结论文件每行一个 JSON 对象：

```json
{"topic": "缓存位置", "conclusion": "离线缓存放在本地 SQLite。", "evidence": "docs/architecture.md"}
```

### 查询

```powershell
# 同时搜文件和结论
python tools/query.py --db inventory.db 部署流程

# 只搜文件、只搜结论
python tools/query.py --db inventory.db --files 配置
python tools/query.py --db inventory.db --notes 缓存

# 仓库状态、索引统计
python tools/query.py --db inventory.db --repos
python tools/query.py --db inventory.db --stats

# 只读 SQL
python tools/query.py --db inventory.db --sql "select kind, count(*) from files group by kind"
```

中文检索说明：默认使用 FTS5 的 `trigram` 分词器，**检索词至少 3 个字**才能走全文索引；1 到 2 个字会自动退回 `LIKE` 模糊匹配。若 SQLite 不支持 `trigram`，采集器会自动改用 `unicode61`，此时按整词匹配。

### 数据库结构

| 表 | 内容 |
|---|---|
| `meta` | 扫描根目录、生成时间、文件数、分词器等元信息 |
| `files` | 每个文件的路径、类型、大小、时间、标题、摘要 |
| `files_fts` | 标题、相对路径、正文的全文索引，`rowid` 对应 `files.id` |
| `repos` | Git 仓库的分支、HEAD、未提交条数 |
| `notes` | 人工结论：主题、结论、证据、记录时间 |

表结构保持简单，可以直接用 SQL 查询。`--sql` 只允许 `select` 或 `with`，连接也以只读方式打开。

### 示例

仓库自带一个假项目，可以直接跑：

```powershell
python tools/collect.py --root example/demo-tree --db example/inventory.db --notes example/notes.jsonl
python tools/query.py --db example/inventory.db 离线缓存
python tools/query.py --db example/inventory.db --stats
```

`example/inventory.db` 已被 `.gitignore` 忽略，不会提交。

## 测试

```powershell
python -m unittest discover -s tests -v
python tools/check_repo.py
```

测试会在系统临时目录里新建一个带中文和空格的目录，造几个 Markdown、Python、CSV、二进制和 JSONL 文件，然后：

- 运行 `collect.py`，检查退出码、数据库文件和表内容；
- 运行 `query.py` 的长词全文检索、短词回退、结论检索、统计和只读 SQL；
- 验证写操作会被 `--sql` 拒绝；
- 验证放在扫描根目录里的数据库不会索引自己；
- 对所有脚本执行 `py_compile`。

结果应为全部通过。

## 发布前检查

`tools/check_repo.py` 扫描仓库中的密钥字段、个人目录和二进制文件。默认规则是通用的；本机特有的项目名或路径写在 `tools/*.local.txt`，这些文件已被忽略，不会提交。也可以把规则放在仓库外：

```powershell
$env:CHECK_REPO_LOCAL_DIR = Join-Path $HOME "private/doc-toolkit"
python tools/check_repo.py
```

## 不包含什么

- **不包含 `build_index.py` 或语义检索**。向量检索交给独立的 `author-archive-rag`，这里只做确定性的目录盘点与关键词查询。
- **不连接服务器、不上传、不扫描远端**。所有操作都在本机。
- **不自动提交 git**。采集只写 `--db` 指定的数据库。
- **不替代源码仓库的测试**。文档模板只约束文档，代码质量仍由代码库自己的测试保证。

## 已知限制

- 排除规则按目录名精确匹配，不支持通配符。
- 符号链接只记录，不跟随。
- 超过 `--max-bytes` 的文本文件只记元数据，不索引正文。
- Git 状态是采集那一刻的快照。
- 数据库会保存绝对路径和最多 200,000 字符的正文，可能包含敏感内容，不要提交或外发。

## 许可

Apache License 2.0，见 [LICENSE](LICENSE)。第三方与来源说明见 [NOTICE](NOTICE)。
