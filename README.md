# LX OS

LX OS 是一款规划中的、基于 Debian Stable 的自主 Linux 桌面发行版，方向为轻量化、现代化桌面体验、普通用户友好、中文环境友好、系统应用自主研发与 AI 辅助。

> **项目状态：0.2 Debian Base（LXOS-003 技术改造验收 PASS；真实可启动 ISO 已构建并通过 QEMU/UEFI 五阶段启动验证）。**
> 仓库包含 0.1 工程基线，Debian Live Build 配置、构建/校验/测试脚本、CI 阶段证据模型与相关文档。
> **真实 ISO 为 1137246208 字节，SHA256 `f8e9754d11c5bf4b6cf6c896f3c588c7d2162e78cc37021e07366c8d9ecd1752`。**
> 交互式桌面/中文/网络运行时、GitHub Actions 真实运行与硬件实机仍未验证；AI 助手与系统更新未开发。

## 1. 项目介绍与目标

以 Debian Stable 为底座，构建可安装、可升级、可维护的轻量桌面系统；关键体验组件由项目自主维护，AI 助手通过受控能力接口辅助用户。详见 [产品说明](docs/product/PRODUCT_SPEC.md)。

## 2. 产品定位

面向普通桌面用户，强调轻量、中文友好与长期演进。不是服务器发行版，不替代 Debian 上游。

## 3. 当前研发阶段

版本 `0.2.0-dev`，阶段 `DEVELOPMENT`。规划版本与状态见 [路线图](docs/product/ROADMAP.md)。

## 4. Debian 技术路线

底座为 Debian Stable 13 "trixie"（经官方页面核实，13.8，2026-11-21）。首发架构 `amd64 / x86_64`。详见 [技术基线](docs/architecture/TECHNICAL_BASELINE.md) 与 [ADR-0001](docs/architecture/ADR/ADR-0001.md)。

## 5. 主要技术栈

Debian Stable 13、APT / DEB、XFCE + LightDM（Live Build 配置已落地）、zh_CN.UTF-8 + Fcitx5、Python 3、systemd、Debian Live Build（配置与脚本已落地）、QEMU/UEFI 测试脚本、pytest、Ruff、mypy、pre-commit、GitHub Actions。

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

## 13. ISO 构建与测试（0.2）

构建管线已实现。只读预检与静态配置校验不需要构建依赖，可随时执行：

```sh
make iso-static-check      # 静态配置检查，不需要 lb
make build-env-check       # 依赖、磁盘、内存、网络只读预检
```

真实配置检查需要 `lb`，缺失时如实返回 BLOCKED（不会由静态 PASS 冒充）：

```sh
make iso-config-check
```

依赖安装后，由维护者显式执行（用户已批准本任务安装缺失组件）：

```sh
make iso-build ISO_BUILD_ARGS="--with-sudo"
make iso-validate
make iso-test
```

本轮已实际产出并通过验证的 ISO：`build/iso/lxos-0.2.0-dev-amd64.iso`
（1137246208 字节，SHA256 见上）。真实结构验证报告在 `build/iso/validation-report.json`，
QEMU 五阶段启动证据在 `build/iso/canonical-qemu/reports/qemu-iso.json` 与串口日志。

相关文档：[初始审计](docs/development/LXOS-002-INITIAL-AUDIT.md) ·
[构建指南](docs/development/LXOS-002-BUILD-GUIDE.md) ·
[QEMU 测试指南](docs/development/LXOS-002-QEMU-TEST-GUIDE.md) ·
[软件包审计](docs/development/LXOS-002-PACKAGE-AUDIT.md) ·
[Live Build 架构](docs/architecture/LXOS_LIVE_BUILD_ARCHITECTURE.md) ·
[验收报告](docs/development/rc/LXOS-002-ACCEPTANCE-REPORT.md) ·
[0.2.0-dev 构建说明](docs/releases/LXOS-0.2.0-dev-BUILD-NOTES.md) ·
[LXOS-003 整改验收总报告](docs/development/rc/LXOS-003/00-LXOS-003-MASTER-ACCEPTANCE.md) ·
[LXOS-003 未解决问题](docs/development/rc/LXOS-003/08-UNRESOLVED-ISSUES.md) ·
[LXOS-003 发布准备结论](docs/development/rc/LXOS-003/09-RELEASE-READINESS.md)。

## 14. 参与开发

阅读 [贡献规范](CONTRIBUTING.md)、[编码规范](docs/development/CODING_STANDARDS.md)、[测试规范](docs/development/TESTING.md) 与 [质量门禁](docs/development/QUALITY_GATES.md)；Issue 与 PR 使用仓库模板。

## 15. AI 辅助开发

AI 必须遵循 [AI 开发规范](docs/development/AI_DEVELOPMENT_WORKFLOW.md) 与 [OpenCode 项目规则](.opencode/rules/lx-os-development.md)：先审查、不重复开发、不删除测试、不自动 Push/Release、不虚报结果。

## 16. 安全政策

漏洞报告方式与处理流程见 [SECURITY.md](SECURITY.md)，工程安全基线见 [安全基线](docs/security/SECURITY_BASELINE.md)。

## 17. 许可证

项目许可证**待项目所有者确认**，本轮未创建正式 `LICENSE` 文件。候选方案分析见最终交付报告。LX OS 不包含上游软件版权；Debian 及各上游组件适用其各自许可证。

## 18. 当前未实现 / 未验证

- 真实 ISO 已产出并通过 xorriso 结构验证、El Torito 引导目录校验及 QEMU/UEFI 五阶段启动验证；
- LXOS-004 已取得真实 XFCE 桌面截图与会话证据、中文显示/字体/输入法环境证据、DHCP/路由/DNS 网络证据；
- 交互式中文逐字输入（拼音→候选→选字→文本→保存重开）仍 NOT_VERIFIED；浏览器网页访问仍 NOT_VERIFIED；GitHub Actions 云端运行仍 NOT_VERIFIED；
- 两次独立构建对比仍 NOT_VERIFIED，ISO 可复现性未给出真实结论；
- 软件包来源证据不足，981 个包保持 S0 `unknown`，未声明 S3/S4 `verified`；
- LXOS-003/004 已提交并推送至 `origin/main`（最新 `5804478...`）；LXOS-005 整改保留本地未提交，未打 Tag、未发布 Release；
- 自研 GUI 应用、系统服务与能力 API、AI 助手、DEB 系统包、安装器、系统更新、硬件兼容性验证均未实现。

## 19. 其他文档

[系统架构](docs/architecture/SYSTEM_ARCHITECTURE.md) · [ADR 索引](docs/architecture/ARCHITECTURE_DECISIONS.md) · [初始仓库审查](docs/development/INITIAL_REPOSITORY_AUDIT.md) · [设计系统](docs/design/DESIGN_SYSTEM.md) · [构建总览](docs/build/BUILD_OVERVIEW.md) · [发布策略](docs/product/RELEASE_POLICY.md) · [发布清单](docs/release/RELEASE_CHECKLIST.md) · [硬件兼容性](docs/hardware/HARDWARE_COMPATIBILITY.md) · [变更日志](CHANGELOG.md) · [行为准则](CODE_OF_CONDUCT.md) · [LXOS-004 总报告](docs/development/rc/LXOS-004/00-LXOS-004-MASTER-ACCEPTANCE.md) · [LXOS-005 总报告](docs/development/rc/LXOS-005/09-MASTER-ACCEPTANCE.md)
