# 质量门禁

## 1. 本地质量门禁

代码修改后至少执行：

```sh
make lint
make format-check
make typecheck
make test
make project-check
make doc-check
make check
```

`make check` 依次执行 Lint、格式检查、类型检查、单元测试、项目自检、文档检查、包构建与包元数据验证；任一步失败即返回非零状态，保留完整错误输出，不隐藏失败。

## 2. Pull Request 门禁

PR 必须：

- 描述修改目的、影响范围、风险与测试；
- 通过 CI（`.github/workflows/ci.yml`）；
- 不包含秘密、未授权二进制文件或无关改动；
- 不删除测试，不引入未经说明的依赖。

## 3. CI 门禁

CI 必需步骤：Checkout、Setup Python、Install Dependencies、Validate Project Metadata、Ruff Lint、Ruff Format Check、Mypy、Pytest、Project Self Check、Documentation Consistency、Build Package、Validate Package、Report。

要求：最小权限（`contents: read`）；不使用 `continue-on-error` 隐藏失败；不发布 Release、不上传 ISO、不推送镜像、不修改仓库、不自动创建 Tag。

## 4. 项目初始化阶段门禁（本轮）

| 门禁 | 验证方式 |
| --- | --- |
| 仓库结构检查 | `make project-check` |
| Python 包安装 | `pip install -e ".[dev]"` |
| Python 导入 | `make project-check`（package_import） |
| Ruff Lint | `make lint` |
| Ruff Formatter | `make format-check` |
| Mypy | `make typecheck` |
| Pytest | `make test` |
| Project Check | `make project-check` |
| Documentation Consistency | `make doc-check` |
| Python Package Build | `make build` |
| Package Validation | `make package-check` |
| CI | 见最终报告（本地验证；远程执行状态如实标注） |
| 文档完整性检查 | `make doc-check` |

## 5. 禁止行为

禁止通过删除测试、降低门禁、忽略失败、将 WARN 描述为 PASS、将计划功能描述为已实现来使流程“变绿”。
