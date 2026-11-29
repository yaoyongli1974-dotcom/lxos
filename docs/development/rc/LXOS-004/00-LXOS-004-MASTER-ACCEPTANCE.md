# LXOS-004 EXECUTION SUMMARY

Report time: `2026-11-29T16:38:58Z`
Project: LX OS `0.2.0-dev` / Debian 13 Trixie / amd64 / XFCE / zh_CN.UTF-8

## 1. BASELINE

| Field | Value |
|---|---|
| Branch | `main` |
| Baseline commit | `6944cd9d1f3e9a696ffc39c74925e0d81ed95e5c` |
| Local HEAD | `6944cd9d1f3e9a696ffc39c74925e0d81ed95e5c` |
| `origin/main` | `6944cd9d1f3e9a696ffc39c74925e0d81ed95e5c`（未推送新提交） |
| Working tree | 本轮整改产生修改，未提交 |
| Remote | `git@github.com:yaoyongli1974-dotcom/lxos.git` |
| Canonical ISO | `build/iso/lxos-0.2.0-dev-amd64.iso` |
| ISO size | `1137246208` bytes |
| ISO SHA256 | `f8e9754d11c5bf4b6cf6c896f3c588c7d2162e78cc37021e07366c8d9ecd1752` |

审计先行，基线审计见 [01-BASELINE-AND-DIFF-AUDIT.md](./01-BASELINE-AND-DIFF-AUDIT.md)。
未执行 `git reset --hard` / `git clean -fdx`，未做宿主机全局安装或系统配置修改。

## 2. PACKAGE PROVENANCE

`/tools/package_provenance.py` 改为显式 S0–S4 证据阶梯：

| Level | Status | 必需证据 |
|---|---|---|
| S0 | `unknown` / `conflict` / `configured` | 无安装源证据、体系架构冲突、仅历史版本 |
| S1 | `download_observed` / `local` / `third_party` | 真实 `apt Get:` 下载记录；来源域名只作分类 |
| S2 | `repository_attributed` | 下载记录与 Packages 索引的版本/体系架构匹配 |
| S3 | `signature_verified` | Release/InRelease 存在明确验签成功日志 |
| S4 | `verified` | DEB 的 SHA256 与 Packages 索引条目一致 |

关键纠正：`signed-by` 配置本身不再产生 `verified`；Debian 域名下载本身只到 S1；体系架构不匹配记 `conflict`；签名失败记 `unknown` 且 `signature_verified=false`。

真实 `build/iso/package-manifest.json` 仍为 **981 个包、全部 S0 `unknown`**、下载记录 0、验签成功记录 0。原因是从真实 chroot 提取的 APT 日志没有 `Get:` 行；这是缺少证据，绝不伪造为 Debian 官方验证。详见 [02-PACKAGE-PROVENANCE.md](./02-PACKAGE-PROVENANCE.md)。

## 3. EL TORITO / EFI

`tools/iso_check.py` 不再把“文件存在”当成“可启动”：

- 新增 `El Torito catalog`、`BIOS El Torito entry`、`UEFI El Torito entry`、`EFI architecture` 四项独立决定性检查；
- 使用 `xorriso -indev ISO -report_el_torito plain` 读取真实引导目录；
- EFI 引导镜像与 EFI bootloader 必须是两个不同文件，不再复用 `/EFI/boot/bootx64.efi`。

 canonical ISO 的真实结果：catalog block `555123`，cat path `/isolinux/boot.cat`，BIOS entry #1 → `/isolinux/isolinux.bin`，UEFI entry #2 → `/boot/grub/efi.img`，EFI bootloader `/EFI/boot/bootx64.efi`；xorriso 列出 296 个文件。`make iso-validate` / `lxos-validate-iso` Overall PASS。详见 [03-EL-TORITO-VALIDATION.md](./03-EL-TORITO-VALIDATION.md)。

## 4. ACCEPTANCE REPORT

修正了报告与事实不一致：

- README / CHANGELOG：LXOS-003 已提交并推送为 `6944cd9...`，不再写“未提交/未推送”；
- LXOS-003 主报告、09 发布评估、02/06/07/08：测试数改为最终 `117 passed`（本轮）与历史 `104 passed`（LXOS-003），GRUB banner 改为真实 `deb13u4`，移除过期“未提交”叙述；
- `docs/development/LXOS-002-BUILD-GUIDE.md`：无效 `lb version` 改为 `lb --version`；
- 历史 LXOS-001/002/初始审计中的“当时未提交/缺依赖”作为历史事实保留。

## 5. CI / ISO

`.github/workflows/iso-build.yml` 仍保持 `workflow_dispatch` 手动触发、最小权限、无自动发布/Tag/Push。新增：

- 12 个具名 CI stage，包括 `desktop_runtime`、`chinese_runtime`、`network_runtime`、`stage_evidence_integrity`；
- 运行时证据步骤调用 `make iso-runtime-test`，从真实 `runtime-evidence.json` 映射桌面/中文/网络阶段；
- 最终产物上传门控同时要求 `iso-validation`、`qemu-test`、`runtime-evidence`、`artifact-integrity` 成功；产物保留 30 天；
- 验收摘要传入 `--commit "${{ github.sha }}"`，阶段 commit 不一致即 FAIL；畸形 stage JSON 记 FAIL、摘要非 PASS 时退出非 0；
- 修正无效 `lb version`。

本地 YAML 解析与 CI 结构测试 PASS；**GitHub Actions 真实云端运行仍 NOT VERIFIED**。详见 [04-CI-VALIDATION.md](./04-CI-VALIDATION.md)。

## 6. QEMU / DESKTOP

- `lxos-test-iso` 真实 QEMU/OVMF 五阶段：`qemu_process`、`uefi_boot`、`bootloader`、`kernel_boot`、`live_system` 全 PASS；内核 `Linux version 6.12.118+deb13-amd64`。
- 新增 `tools/qemu_runtime_probe.py`：真实登录 Live 用户、采集 QEMU monitor `screendump` 与串口会话证据，报告 `build/iso/runtime-evidence/runtime-evidence.json` Overall PASS、exit 0。
- 截图 `runtime-desktop.ppm` 为 1280×800 PPM、43 种有效颜色；串口 `ps` 证据含 `xfce4-session`、`xfwm4`，`loginctl` 有 seat0 tty1 图形会话。真实 XFCE 桌面 PASS。详见 [05-RUNTIME-EVIDENCE.md](./05-RUNTIME-EVIDENCE.md)。

## 7. CHINESE ENVIRONMENT

真实 Live 会话证据：

- `LANG=zh_CN.UTF-8`；`locale -a` 包含 `zh_CN.utf8`；
- `fc-match "Noto Sans CJK SC"` → `NotoSansCJK-Regular.ttc`；
- `GTK_IM_MODULE=fcitx`、`QT_IM_MODULE=fcitx`、`XMODIFIERS=@im=fcitx`；
- 截图中的桌面应用菜单显示中文（如“所有应用程序”“主文件夹”“回收站”）。

中文显示与 Fcitx 环境 PASS。**真实逐字中文输入（按键→候选→上屏）仍 NOT VERIFIED**，需交互式自动化或人工录屏；本轮未伪造该证据。

## 8. NETWORK

真实 Live 会话证据：`ens3` 通过 DHCP 获得 `10.0.2.15/24`，默认路由 `10.0.2.2`，`getent hosts deb.debian.org` 返回 `198.18.0.170`。`NetworkManager` 状态 active。

网络接口、路由、DNS 解析 PASS。**浏览器实际网页访问与外网连通性 NOT VERIFIED**。

## 9. TEST RESULTS

`make PYTHON=.venv/bin/python check` → `GATE_RC=0`：

- `ruff check` / `ruff format --check`：PASS；
- `mypy strict`：PASS（14 个源文件）；
- `pytest`：**117 passed**；
- `project-check` / `doc-check`：PASS；
- wheel + sdist 构建与 `package-check`：PASS。

真实命令结果：`lxos-validate-iso` PASS；`lxos-test-iso` PASS；`qemu_runtime_probe.py` PASS；`artifact_binding.py` PASS。日志见 `build/test/reports/lxos004-quality-gate-prelim.log` 与 [06-TEST-REPORT.md](./06-TEST-REPORT.md)。

## 10. UNVERIFIED / BLOCKED

| 项目 | 状态 | 原因 |
|---|---|---|
| 供应链 S3 / S4（`verified`） | NOT VERIFIED | 真实 chroot APT 日志没有 `Get:` 行，也没有可配对的签名成功日志与 DEB 哈希；981 包全部诚实标记 S0 |
| GitHub Actions 真实运行 | NOT VERIFIED | 工作流已配置并通过本地结构测试，但未触发云端 run |
| 交互式中文逐字输入 | NOT VERIFIED | 仅有环境变量/字体/显示证据，未做按键注入与候选上屏录屏 |
| 浏览器网页访问 | NOT VERIFIED | 仅验证接口、路由与 DNS |
| Secure Boot / 实机硬件 | NOT VERIFIED | 本轮仅 KVM/OVMF 虚拟环境 |
| 提交 / 推送 / Tag / Release | BLOCKED（授权边界） | 用户未授权本轮提交推送；未执行 |

## 11. ACCEPTANCE

**LXOS-004 最终状态：CONDITIONAL PASS（有条件通过）**

- P0-01（来源证据不足）：代码级 PASS；真实 S3/S4 NOT VERIFIED，保持 S0 诚实结论。
- P0-02（EFI 与 El Torito 混淆）：PASS，真实 ISO 引导目录已逐项验证。
- P1-03（报告一致性）：PASS，已修正过期/矛盾陈述与命令。
- P1-04（Actions 真实构建）：代码/配置 PASS，真实运行 NOT VERIFIED。
- P1-05（桌面/中文/网络运行）：本地真实 QEMU 证据 PASS；交互式中文输入与浏览器 NOT VERIFIED。
- P1-06（ISO/哈希/commit/报告关联）：PASS，`artifact-binding.json` 关联并哈希全部报告；`build-info.json` 已更新到当前源码 commit `6944cd9...`。
- P1-07（失败证据系统化）：PASS，统一状态模型、退出码、畸形 stage/commit 不一致检测。

真实 ISO 发布就绪仍为 **NOT READY**：上述 UNVERIFIED 项需在专用环境或人工交互中补齐后，才可升级为 PASS。

## 12. GIT

- 基线、当前 HEAD、远端 `main` 均为 `6944cd9...`；本轮未产生新提交。
- 工作区存在 LXOS-004 修改（代码、测试、文档、新工具），未提交、未推送、未打 Tag、未创建 Release。
- 无 ISO/密钥/缓存等生成物纳入待提交范围；`make check` 保持 Python-only 快速门禁。
