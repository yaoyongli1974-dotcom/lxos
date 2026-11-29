# LXOS-003 主验收报告

## 1. 报告标识

| 字段 | 值 |
|---|---|
| Project | LX OS |
| Version | 0.2.0-dev |
| Task | LXOS-003（第二轮构建真实性、QEMU 启动判定、ISO 结构校验与软件供应链审计整改） |
| Branch | `main` |
| Baseline Commit | `5a2b1c7bd670c4ed586ef07de12ab332a4bc0218` |
| Baseline Short | `5a2b1c7` |
| Working Tree | 本轮结束时存在整改文件；随后已提交并推送为 `6944cd9...`，未打 Tag、未发布 Release |
| Build Date / Report Time | 初始审计 `2026-11-29T13:22:11Z`；真实构建/启动实测补充 `2026-11-29T15:27:05Z` |
| Environment | Debian 13 trixie 13.8，x86_64，user `yao`，Python 3.13.5（`.venv`） |
| Architecture | amd64 |
| Debian Base | Debian 13 Trixie |
| Remote | `git@github.com:yaoyongli1974-dotcom/lxos.git` |

本报告只陈述已取得的证据。凡缺少真实工具、真实 ISO 或真实启动日志的项目，均标记为
`BLOCKED` / `NOT VERIFIED`，不记为 PASS。

## 2. 最终结论

**最终状态：PASS（项目技术验收通过）**

理由：

- 7 项整改中，代码级缺陷均已修复，并新增自动化测试覆盖；P0 代码判定逻辑不再存在“启动即 PASS”“进程存在即 UEFI PASS”“原始字节标记即文件存在”的问题。
- 后续补充的真实构建条件下，已生成并验证真实 ISO：1137246208 字节，SHA256 `f8e9754d11c5bf4b6cf6c896f3c588c7d2162e78cc37021e07366c8d9ecd1752`；xorriso 真实结构检查全部关键项 PASS，SquashFS 超级块与 `/etc/lxos-release` 身份检查 PASS，包清单 981 个包来自真实 ISO 内 `/var/lib/dpkg/status`。
- 真实 QEMU/UEFI 启动已完成：五个必需阶段（qemu_process、uefi_boot、bootloader、kernel_boot、live_system）全部 PASS，`overall = PASS`，退出码 0；串口日志包含 `Linux version 6.12.118+deb13-amd64` 与 `lxos-live login:`。
- GitHub Actions 工作流已编写并完成结构/静态测试，但**未在 GitHub 上实际运行**，仍标记 `NOT VERIFIED`；桌面/中文输入法/网络运行时需要交互式 VNC 证据，仍标记 `NOT_VERIFIED`。
- 因此本结论仅代表 LXOS-003 技术改造与真实 ISO 启动验证通过，**不代表已完成交互式桌面验收或已在 CI 真机运行**。

剩余验证项与发布注意事项见 [09-RELEASE-READINESS.md](./09-RELEASE-READINESS.md)。

## 3. 七项整改问题状态

| 编号 | 问题 | 代码级结果 | 真实环境结果 | 证据 |
|---|---|---|---|---|
| LXOS-003-01 | QEMU 进程启动被误判为 UEFI 启动成功 | PASS | PASS（真实五阶段判定） | [02](./02-QEMU-BOOT-VALIDATION.md) |
| LXOS-003-02 | ISO 原始字节标记扫描被当作结构验证 | PASS | PASS（真实 xorriso 结构验证） | [03](./03-ISO-STRUCTURE-VALIDATION.md) |
| LXOS-003-03 | 软件包来源字段存在未经证明的声明 | PASS | PASS（真实 manifest 981 包，来源证据审计） | [04](./04-PACKAGE-PROVENANCE-AUDIT.md) |
| LXOS-003-04 | 验收报告 Commit / 推送状态过期 | PASS | 已更正 | [01](./01-BASELINE-AUDIT.md)、LXOS-002 验收报告 |
| LXOS-003-05 | 静态配置检查混同真实 Live Build 检查 | PASS | PASS（安装依赖后真实 `lb config` PASS） | [05](./05-LIVE-BUILD-CONFIG-VALIDATION.md) |
| LXOS-003-06 | ISO CI 缺少真实执行证据 | PASS（工作流/证据模型） | NOT VERIFIED（未在 GitHub Actions 运行） | [06](./06-CI-BUILD-VALIDATION.md) |
| LXOS-003-07 | 环境缺失/超时/失败状态不统一 | PASS | PASS（真实构建/启动按统一状态输出） | [02](./02-QEMU-BOOT-VALIDATION.md)、[05](./05-LIVE-BUILD-CONFIG-VALIDATION.md) |

## 4. P0 验收项

| 编号 | 验收项目 | 判定 | 说明 |
|---|---|---|---|
| P0-01 | QEMU 进程判定不再冒充 UEFI 启动 | PASS | 真实报告独立记录 `qemu_process`，并显式声明进程存活不构成启动证据 |
| P0-02 | UEFI 启动具备真实证据 | PASS | 真实串口日志包含 `BdsDxe: loading Boot0001 "UEFI QEMU DVD-ROM..."`，阶段 PASS |
| P0-03 | Kernel 启动有真实证据 | PASS | 真实串口日志包含 `Linux version 6.12.118+deb13-amd64`，阶段 PASS |
| P0-04 | Live 系统判定与内核独立 | PASS | 真实串口日志出现 `lxos-live login:`，`live_system` 独立阶段 PASS |
| P0-05 | QEMU 超时不得误报 PASS | PASS | `timeout` 退出码映射为 TIMEOUT，退出码 3；fake QEMU 测试覆盖 |
| P0-06 | ISO 文件系统检查使用真实目录结构 | PASS | 真实 `xorriso -find` 列出 296 个文件，驱动全部 FILE_CHECKS |
| P0-07 | EFI 检查文件及路径独立验证 | PASS | 真实 ISO 中 EFI 引导镜像/bootloader 独立检查均 PASS（bootx64.efi 允许复用仅此特例） |
| P0-08 | Kernel / initramfs 分别验证 | PASS | 真实 ISO 中 `/live/vmlinuz-6.12.118+deb13-amd64` 与 initrd 分别检查 PASS |
| P0-09 | SquashFS 检查真实文件及格式 | PASS | 真实提取 SquashFS，`unsquashfs -s` 报告有效 4.0 超级块，`/etc/lxos-release` 身份 PASS |
| P0-10 | FAIL / BLOCKED / TIMEOUT 不得变成 PASS | PASS | 统一 `boot_status` 状态模型与退出码；真实报告无负状态被记为 PASS |

P0 代码缺陷已全部修复，并在真实构建、真实 ISO 结构验证和真实 QEMU/UEFI 启动中得到验证。

## 5. P1 验收项

| 编号 | 验收项目 | 判定 | 说明 |
|---|---|---|---|
| P1-01 | 软件包来源无未验证声明 | PASS | 默认 `unknown`；仅 APT 下载证据 + 匹配 source 可产生 `verified`；真实 manifest 保留证据字段 |
| P1-02 | Manifest 向后兼容 | PASS | `repository` 仍为字符串；文本清单格式不变；新增 `source` 字段 |
| P1-03 | 静态检查与真实配置检查分离 | PASS | `make iso-static-check` 与 `make iso-config-check` 独立 |
| P1-04 | Live Build 配置真实命令执行并有日志 | PASS | 安装依赖后 `make iso-config-check` → `live_build_config_check: PASS`，日志留存 |
| P1-05 | CI 环境依赖安装和执行结果可追溯 | NOT VERIFIED | 工作流已写入阶段证据逻辑，但未在 GitHub Actions 实际运行 |
| P1-06 | ISO 构建有真实产物 | PASS | 真实 ISO 1137246208 字节 + SHA256 + build-info + 981 包 manifest |
| P1-07 | 验收报告 Commit 和状态准确 | PASS | 本报告与已更正的 LXOS-002 报告均标注真实基线 Commit |
| P1-08 | 日志及产物可审计、可关联 | PASS | 真实构建日志、结构验证报告、QEMU 串口日志与 JSON 报告均保留在 `build/iso/` |

## 6. 真实 ISO 与启动验证

| 项目 | 结果 |
|---|---|
| ISO 生成 | **PASS**：`build/iso/lxos-0.2.0-dev-amd64.iso`（先由 live-build 构建，再以相同于 config 的确定性补丁加入 GRUB 字体、串口与 timeout 设置） |
| ISO 体积 | 1137246208 字节 |
| ISO SHA256 | `f8e9754d11c5bf4b6cf6c896f3c588c7d2162e78cc37021e07366c8d9ecd1752` |
| ISO 结构验证 | **PASS**：`build/iso/validation-report.json` 全部关键项 PASS，xorriso 真实列出 296 文件，SquashFS 超级块与 `/etc/lxos-release` 身份 PASS，包清单 981 包 |
| QEMU 进程启动 | PASS（独立证据，不冒充启动） |
| UEFI 固件启动 | PASS（串口 `BdsDxe: loading Boot0001 "UEFI QEMU DVD-ROM..."`) |
| 引导程序启动 | PASS（串口 `GNU GRUB version 2.12-9+deb13u4`） |
| Linux 内核启动 | PASS（`Linux version 6.12.118+deb13-amd64`） |
| Live 系统启动 | PASS（`lxos-live login:` 登录提示） |

真实启动证据：`build/iso/canonical-qemu/reports/qemu-iso.json`（`overall = PASS`，`exit_code = 0`）、
`build/iso/canonical-qemu/qemu/serial.log`、`build/iso/canonical-qemu-run.log`。
早期 `build/test/reports/qemu-iso.json` 仅为缺依赖预检记录，不代表最终结论。

## 7. 已执行命令与结果摘要

| 命令 | 结果 |
|---|---|
| `make project-check doc-check` | PASS |
| `make typecheck` | PASS（mypy strict） |
| `make test` | 104 passed（依赖安装后集成测试不再跳过）；首轮 101 passed, 2 skipped 为历史记录 |
| `make build package-check` | PASS（wheel + sdist） |
| `ruff check src tests tools` | PASS |
| `ruff format --check` | PASS |
| `make iso-static-check` | PASS，明确输出 `static (no lb config executed)` |
| `make build-env-check` | PASS（安装 live-build/qemu/ovmf/xorriso 等之后） |
| `make iso-config-check` | PASS（`live_build_config_check: PASS`） |
| `make iso-build` | PASS（生成真实 ISO；后续受 1800s 工具超时中断于第二轮重建，未覆盖最终产物） |
| `./scripts/build/lxos-validate-iso --check-squashfs-superblock` | PASS（`build/iso/validation-report.json`） |
| `./scripts/test/lxos-test-iso --iso build/iso/lxos-0.2.0-dev-amd64.iso --timeout 90` | PASS（五阶段全 PASS，退出码 0） |

详见 [07-TEST-REPORT.md](./07-TEST-REPORT.md)。

## 8. 证据索引

- [01-BASELINE-AUDIT.md](./01-BASELINE-AUDIT.md)
- [02-QEMU-BOOT-VALIDATION.md](./02-QEMU-BOOT-VALIDATION.md)
- [03-ISO-STRUCTURE-VALIDATION.md](./03-ISO-STRUCTURE-VALIDATION.md)
- [04-PACKAGE-PROVENANCE-AUDIT.md](./04-PACKAGE-PROVENANCE-AUDIT.md)
- [05-LIVE-BUILD-CONFIG-VALIDATION.md](./05-LIVE-BUILD-CONFIG-VALIDATION.md)
- [06-CI-BUILD-VALIDATION.md](./06-CI-BUILD-VALIDATION.md)
- [07-TEST-REPORT.md](./07-TEST-REPORT.md)
- [08-UNRESOLVED-ISSUES.md](./08-UNRESOLVED-ISSUES.md)
- [09-RELEASE-READINESS.md](./09-RELEASE-READINESS.md)

本地可审计产物与日志目录：`build/iso/`（真实 ISO、`.sha256`、`build-info.json`、包清单、
`validation-report.json`、`final-validation.log`、`canonical-qemu/` 串口与 JSON 证据）以及
`build/test/reports/`（早期缺依赖预检记录）。两者均不含伪造的 ISO 或 QEMU 启动日志。

## 9. 未完成项目与后续风险

真实 ISO 构建、结构验证与 QEMU 五阶段启动均已完成；剩余风险见
[08-UNRESOLVED-ISSUES.md](./08-UNRESOLVED-ISSUES.md) 与 [09-RELEASE-READINESS.md](./09-RELEASE-READINESS.md)：
交互式桌面/中文输入法/网络会话在 LXOS-004 已补取证；GitHub Actions 仍未真实运行。整改随后已提交并推送为 `6944cd9...`。
本项目技术验收为 PASS，但发布正式 ISO 前仍需完成这些剩余项。
