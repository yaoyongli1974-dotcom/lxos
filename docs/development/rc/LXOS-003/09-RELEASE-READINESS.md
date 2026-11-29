# LXOS-003 发布就绪评估

## 1. 结论

**发布状态：NOT READY（尚不可对外发布 ISO）**

**任务验收状态：PASS（项目技术改造验收通过）**

PASS 表示：7 项整改代码缺陷已修复、自动化测试已补齐、真实 ISO 已构建并通过结构验证、
QEMU/UEFI 五阶段启动全部 PASS。它**不表示**交互式桌面/中文会话已验收、GitHub Actions
已真实运行、或代码已提交推送。对外发布前必须完成后两类取证。

## 2. 已具备的发布前置条件

| 条件 | 状态 |
|---|---|
| Debian 13 Trixie / amd64 / XFCE / zh_CN 设计保持不变 | PASS |
| Live Build 配置、包清单、系统身份未被重复建设 | PASS |
| QEMU 五阶段判定与证据模型 | PASS（代码、测试与真实启动） |
| ISO xorriso 结构检查模型 | PASS（代码、测试与真实 ISO） |
| 软件包来源证据模型与兼容接口 | PASS（代码、测试与真实 manifest） |
| 静态配置与真实配置分离 | PASS（安装依赖后真实 `lb config` PASS） |
| CI 阶段证据与产物门控 | PASS（代码与本地结构测试；Actions 尚未运行） |
| 自动化质量门禁 | PASS（最终 104 passed；ruff/mypy/build/package-check 均通过） |
| 验收报告 Commit 与状态一致性 | PASS |
| 真实 ISO 构建与 SHA256 | PASS（1137246208 字节，`f8e9754d…75 2`） |
| ISO 关键结构 + SquashFS 超级块/身份 | PASS（`build/iso/validation-report.json`） |
| QEMU UEFI 固件/GRUB/内核/Live 启动 | PASS（`build/iso/canonical-qemu/reports/qemu-iso.json`） |

## 3. 尚缺的发布硬性条件

| 条件 | 当前状态 | 阻断影响 |
|---|---|---|
| 交互式 XFCE 桌面会话取证 | NOT VERIFIED | 无法证明图形会话可用 |
| 中文输入法运行时取证 | NOT VERIFIED | 无法证明 Fcitx5/拼音可用 |
| 网络运行时取证 | NOT VERIFIED | 无法证明 NetworkManager 可用 |
| 真实 GitHub Actions run 记录 | NOT VERIFIED | 工作流仅完成静态结构测试，未在 Actions 运行 |
| 代码提交与推送 | DONE | 已提交并推送 `6944cd9...`；无 Tag/Release |

## 4. 发布前验收清单

1. 使用 VNC/截图或交互式 QEMU 会话，登录 `lxos` 用户，记录 XFCE 桌面与中文字体渲染证据；
2. 在 Live 会话中记录 Fcitx5 拼音切换与输入证据；
3. 在 Live 会话中记录 NetworkManager 网络连通证据；
4. 在 GitHub Actions 手动触发 `iso-build.yml`，保存 run URL、阶段 JSON 与上传产物；
5. 确认最终 ISO 的 SHA256 与本报告一致；
6. 仅在用户明确授权后提交、推送、打 Tag 或发布 Release。

## 5. 风险清单

| 风险 | 等级 | 说明 |
|---|---|---|
| 交互式运行时未验证 | 中 | 桌面/中文/网络需要人工或 VNC 证据，脚本不能凭 ISO 内容推断 |
| CI 未真实运行 | 中 | 工作流已静态检查，但依赖版本与 runner 行为需在 Actions 验证 |
| 报告与提交同步 | 低 | LXOS-003 PASS 后已提交推送；LXOS-004 变更需再次同步 |
| 产物可复现性 | 低 | 最终 ISO 由 live-build 产物加确定性引导补丁构成，config 已包含对应补丁以保证复现 |
| 报告证据滞后 | 低 | 后续任何重建都必须同步更新 ISO 哈希、manifest、验证与启动报告 |

## 6. 后续版本建议（LXOS-004 / 后续）

- 将 VNC 桌面截图、中文输入、网络连通纳入自动化回归，并用真实证据判定 PASS；
- 用真实 Actions run 校验 `ci_stage_status.py` 阶段证据链；
- 建立 ISO 产物哈希与报告的可追溯索引，避免人工回填遗漏；
- 将对硬件实机、Secure Boot、持久化的测试拆为独立后续任务；
- 维持 `make check` 快速门禁与 ISO 专项门禁分离，避免普通开发被高资源构建阻断。

## 7. 最终原则

脚本存在不代表功能可用；命令执行不代表系统启动；CI 配置存在不代表流水线成功。
本项目已取得真实 ISO 与真实启动证据，技术验收 PASS；但在交互式运行时证据、Actions 真实运行
和用户授权发布之前，ISO 仍保持 NOT READY 状态。
