# 安全策略

## 支持的版本

当前 `main` 分支接收安全修复。

## 报告漏洞

请不要在公开 Issue 中粘贴可利用细节、私人路径或数据库内容。

优先使用 GitHub 的私密漏洞报告：

https://github.com/John-Sayer/doc-toolkit/security/advisories/new

如果该入口不可用，请开一个不含敏感信息的 Issue，说明需要私密渠道。

## 范围

- `collect.py` 的目录遍历、符号链接、路径处理和排除规则绕过；
- `query.py` 的 SQL 注入、只读限制绕过和查询结果泄露；
- SQLite 数据库文件的权限、内容残留或意外提交；
- 依赖和构建链。

## 不在范围

- 用户自己把 `inventory.db`、私有文档或个人路径提交到公开仓库；
- 操作系统、Python 或 SQLite 自身的漏洞。
