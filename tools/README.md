# tools/ — 工程工具

## 当前用途

存放仓库内的轻量 Python 命令行工具，全部使用标准库，不修改宿主系统、不联网、不需要 root。

| 工具 | 作用 |
| --- | --- |
| `project_check.py` | 仓库健康自检（结构、版本、导入、文档、CI、测试） |
| `doc_check.py` | 文档一致性检查（链接、命令、版本、路线图、CI 契约） |
| `package_check.py` | 构建产物元数据验证（`dist/` 中的 wheel 与 sdist） |

运行方式见根目录 `Makefile`：`make project-check`、`make doc-check`、`make package-check`。

## 后续内容

- 依赖许可证与来源清单生成；
- 变更日志一致性校验；
- 发行制品清单生成。

## 当前状态

已实现（本轮）。以上三个工具均已实现并接入 `make check` 与 CI。

## 实现阶段

0.1 Project Foundation。
