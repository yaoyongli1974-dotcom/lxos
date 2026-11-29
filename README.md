# LX OS

LX OS 是一款规划中的、基于 Debian Stable 的自主 Linux 桌面发行版，方向为轻量化、现代化桌面体验、普通用户友好、中文环境友好、系统应用自主研发与 AI 辅助。

> **项目状态：研发初始化阶段（0.1 Project Foundation）。**
> 当前仓库只包含工程基线（目录、规范、Python 元信息、测试、工具链、CI 与文档）。
> **尚无桌面环境、ISO、硬件支持验证、AI 助手或系统更新功能。**

## 1. 项目介绍与目标

以 Debian Stable 为底座，构建可安装、可升级、可维护的轻量桌面系统；关键体验组件由项目自主维护，AI 助手通过受控能力接口辅助用户。详见 [产品说明](docs/product/PRODUCT_SPEC.md)。

## 2. 产品定位

面向普通桌面用户，强调轻量、中文友好与长期演进。不是服务器发行版，不替代 Debian 上游。

## 3. 当前研发阶段

版本 `0.1.0-dev`，阶段 `DEVELOPMENT`。规划版本与状态见 [路线图](docs/product/ROADMAP.md)。

## 4. Debian 技术路线

底座为 Debian Stable 13 "trixie"（经官方页面核实，13.8，2026-11-21）。首发架构 `amd64 / x86_64`。详见 [技术基线](docs/architecture/TECHNICAL_BASELINE.md) 与 [ADR-0001](docs/architecture/ADR/ADR-0001.md)。

## 5. 主要技术栈

Debian Stable、APT / DEB、XFCE（规划）、Python 3、GTK4 / PyGObject（规划）、systemd（规划）、Debian Live Build（规划）、pytest、Ruff、mypy、pre-commit、GitHub Actions。当前已落地的只有 Python 工程工具链与 CI 配置。

## 6. 研发路线图

0.1 Foundation → 0.2 Debian Base → 0.3 Desktop → 0.4 System Apps → 0.5 Alpha → 0.6 AI MVP → 0.7 Beta → 0.8 Hardware → 0.9 RC → 1.0 Stable。完整状态见 [路线图](docs/product/ROADMAP.md)。

## 7. 开发环境要求

Linux（Debian Stable 或 Ubuntu LTS）、Python >= 3.12、Git、make。详见 [开发环境](docs/development/DEVELOPMENT_ENVIRONMENT.md)。

## 8. 安装开发依赖

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
make install-dev
```

## 9. 运行测试

```sh
make test
```

## 10. 运行代码检查

```sh
make lint
make format-check
make typecheck
```

## 11. 执行项目自检

```sh
make project-check
make doc-check
```

自检工具支持 JSON 输出：`python tools/project_check.py --json`。

## 12. 完整质量门禁

```sh
make check
```

依次执行 Lint、格式检查、类型检查、测试、项目自检、文档检查、包构建与包验证；失败返回非零状态。详见 [质量门禁](docs/development/QUALITY_GATES.md)。

## 13. 参与开发

阅读 [贡献规范](CONTRIBUTING.md)、[编码规范](docs/development/CODING_STANDARDS.md)、[测试规范](docs/development/TESTING.md) 与 [质量门禁](docs/development/QUALITY_GATES.md)；Issue 与 PR 使用仓库模板。

## 14. AI 辅助开发

AI 必须遵循 [AI 开发规范](docs/development/AI_DEVELOPMENT_WORKFLOW.md) 与 [OpenCode 项目规则](.opencode/rules/lx-os-development.md)：先审查、不重复开发、不删除测试、不自动 Push/Release、不虚报结果。

## 15. 安全政策

漏洞报告方式与处理流程见 [SECURITY.md](SECURITY.md)，工程安全基线见 [安全基线](docs/security/SECURITY_BASELINE.md)。

## 16. 许可证

项目许可证**待项目所有者确认**，本轮未创建正式 `LICENSE` 文件。候选方案分析见最终交付报告。LX OS 不包含上游软件版权；Debian 及各上游组件适用其各自许可证。

## 17. 当前未实现功能

桌面环境定制、自研 GUI 应用、系统服务与能力 API、AI 助手、DEB 系统包、ISO 构建、安装器、系统更新、硬件兼容性验证、虚拟机/真实硬件测试——全部未实现。

## 18. 其他文档

[系统架构](docs/architecture/SYSTEM_ARCHITECTURE.md) · [ADR 索引](docs/architecture/ARCHITECTURE_DECISIONS.md) · [初始仓库审查](docs/development/INITIAL_REPOSITORY_AUDIT.md) · [设计系统](docs/design/DESIGN_SYSTEM.md) · [构建总览](docs/build/BUILD_OVERVIEW.md) · [发布策略](docs/product/RELEASE_POLICY.md) · [发布清单](docs/release/RELEASE_CHECKLIST.md) · [硬件兼容性](docs/hardware/HARDWARE_COMPATIBILITY.md) · [变更日志](CHANGELOG.md) · [行为准则](CODE_OF_CONDUCT.md)
