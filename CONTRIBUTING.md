# 贡献指南

## 报告问题

在 Issue 中说明：

- Python 版本、操作系统和 SQLite 是否支持 FTS5；
- 使用的命令和参数；
- 期望结果、实际结果和完整报错；
- 能复现问题的最小目录结构或示例文件。

不要提交 `inventory.db`、个人路径、私有文档或包含敏感正文的数据库。

## 提交修改

1. Fork 仓库并从 `main` 创建分支。
2. 保持改动聚焦，一个 PR 解决一个问题。
3. 不引入第三方运行时依赖；工具只使用 Python 标准库。
4. 修改 `collect.py`、`query.py` 或模板后运行：

```powershell
python -m unittest discover -s tests -v
python tools/check_repo.py
```

5. 在 PR 中说明改动、测试结果和兼容性影响。

## 代码风格

- 保持 SQLite 表结构和 `--sql` 只读限制不变，除非 PR 明确说明迁移方案。
- 新增排除目录、文件类型或查询参数时，补对应测试。
- 模板改动保持六个文件的职责边界，不把状态、决策和待办混在一起。
- 不提交 `inventory.db`、`*.local.txt`、缓存或生成产物。

## 许可

提交的贡献按 Apache License 2.0 授权。
