# 开发环境

## 1. Linux 开发环境

推荐 Debian Stable（当前 13 "trixie"）或 Ubuntu LTS。构建 LX OS 系统镜像时应使用 Debian 环境；普通 Python 工程开发可在任一上述环境完成。

当前实测环境：Debian GNU/Linux 13 (trixie)，Python 3.13.5。

## 2. 基础依赖

- Git（>= 2.40）
- Python >= 3.12，包含 `venv` 与 `pip`
- `make`
- `build-essential`（仅在需要编译本地扩展时）
- 常用开发工具（编辑器、ShellCheck，建议）

CI 使用 GitHub Hosted Runner（`ubuntu-24.04`），Python 矩阵为 3.12 与 3.13，与开发环境和 Debian 13 目标底座兼容。

## 3. Python 虚拟环境

在项目根目录执行：

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
make install-dev
```

退出虚拟环境：

```sh
deactivate
```

清理（删除本地虚拟环境与缓存，不影响仓库源码）：

```sh
rm -rf .venv .pytest_cache .mypy_cache .ruff_cache
```

`.venv/` 已在 `.gitignore` 中，不会被提交。

## 4. 开发命令

以下命令均由根目录 `Makefile` 提供并已在本地验证：

| 命令 | 作用 |
| --- | --- |
| `make help` | 显示可用目标 |
| `make install-dev` | 以可编辑模式安装项目与开发依赖 |
| `make lint` | Ruff Lint 检查 |
| `make format` | Ruff 格式化（会修改文件） |
| `make format-check` | 仅检查格式，不修改文件 |
| `make typecheck` | mypy 类型检查 |
| `make test` | pytest 测试 |
| `make project-check` | 仓库健康自检 |
| `make doc-check` | 文档一致性检查 |
| `make build` | 构建 wheel 与 sdist 到 `dist/` |
| `make package-check` | 验证构建产物元数据 |
| `make check` | 完整本地质量门禁 |
| `make pre-commit` | 对所有文件运行 pre-commit 钩子 |
| `make clean` | 清理构建产物与缓存 |

也可直接运行 `python tools/project_check.py`（支持 `--json`）与 `python tools/doc_check.py`。

## 5. Windows

Windows **不作为 LX OS 系统构建主环境**。如需参与 Python 层面的开发，可采用：

- WSL2（推荐）；
- 虚拟机中运行 Debian/Ubuntu；
- SSH 到 Debian 开发环境。

不要求也不支持在原生 Windows 上直接构建完整 Debian 系统或 ISO。

## 6. 依赖来源

开发依赖仅来自 PyPI，版本范围声明于 `pyproject.toml` 的 `[project.optional-dependencies] dev`。
项目本身无运行时依赖。版本范围上限用于避免未经审查的破坏性升级。
