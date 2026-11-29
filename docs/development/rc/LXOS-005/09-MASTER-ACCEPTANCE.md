# LXOS-005 主验收报告

## 1. 结论

| 项目 | 状态 |
|---|---|
| LXOS-005 技术整改 | **CONDITIONAL PASS** |
| ISO 正式发布就绪 | **NOT READY** |

CONDITIONAL PASS 仅表示 P1/P2/P4/P5/P6 的代码与本地真实证据已完成；端到端中文输入、GitHub Actions 云端运行、两次独立构建对比仍未验证，不能作为生产发布依据。

## 2. 基线与产物身份

| 字段 | 值 |
|---|---|
| Baseline / 当前 HEAD | `58044786fc3eb0972661f7f7cebd76258098f907` |
| 工作区 | LXOS-005 修改保留本地，未提交、未推送、未打 Tag、未发布 Release |
| ISO | `build/iso/lxos-0.2.0-dev-amd64.iso` |
| ISO 大小 | 1137246208 字节 |
| ISO SHA256 | `f8e9754d11c5bf4b6cf6c896f3c588c7d2162e78cc37021e07366c8d9ecd1752` |
| 包清单 | 981 包，全部 S0 `unknown`，manifest SHA256 `1c567361c72cbc643d8a03366c5d34064c9b8d1120f4825198a4f2f1932e46be` |
| 绑定 | `artifact_binding.py` Overall PASS，12 项检查 + 5 个报告 SHA256 |
| build-info | 强身份：commit `58044786...`、`commit_dirty=dirty`、`build_type=local` |

原始 ISO 在 `5a2b1c7...` 构建，后续 GRUB/font/console 修复已包含在 `5804478...`，因此 build-info 重新生成指向当前发布源码 commit；该事实在报告中如实保留。

## 3. 交付物与状态

| 编号 | 交付物 | 状态 |
|---|---|---|
| 00 | 基线审计 `00-LXOS-005-BASELINE-AUDIT.md` | PASS |
| 01 | CI 身份/阶段生命周期 `02-CI-AUTHENTICITY-REPORT.md` | PASS（代码）/ NOT VERIFIED（Actions） |
| 02 | 绑定强化 `03-ARTIFACT-BINDING.md` | PASS（本地）/ NOT VERIFIED（云端） |
| 03 | 中文端到端 `06-CHINESE-E2E-REPORT.md` | NOT VERIFIED |
| 04 | 网络与恢复 `04-NETWORK-RESILIENCE-REPORT.md` | PASS（QEMU）/ NOT VERIFIED（浏览器） |
| 05 | APT 供应链闭环 `05-APT-SUPPLY-CHAIN-REPORT.md` | PASS（代码）/ S0 only（证据） |
| 06 | 可复现性 `07-REPRODUCIBILITY-REPORT.md` | PASS（工具）/ NOT VERIFIED（两构建） |
| 07 | 测试 `08-TEST-REPORT.md` | PASS |
| 08 | 主验收 `09-MASTER-ACCEPTANCE.md` | PASS（如实结论） |
| 09 | CI 工作流/脚本/工具代码 | PASS（本地静态与语法） |
| 10 | 强身份 build-info | PASS |
| 11 | 网络 HTTP/HTTPS/断链恢复探针 | PASS |
| 12 | 中文输入探针 | NOT VERIFIED |
| 13 | 可复现性检查工具 | PASS |
| 14 | README/CHANGELOG 更新 | PASS |
| 15 | 最终质量门禁 | PASS（见日志） |
| 16 | 未验证项清单 | PASS（如实列出） |
| 17 | 发布就绪评估 | NOT READY |
| 18 | Git 状态 | 本地未提交 |
| 19 | 19 项交付汇总 | 本报告 |

## 4. 关键真实证据

- ISO 结构：xorriso PASS，296 文件，El Torito BIOS/UEFI 条目有效，SquashFS 4.0 与 `/etc/lxos-release` PASS；
- QEMU/UEFI 五阶段：固件、GRUB、内核 `6.12.118+deb13-amd64`、Live 登录均 PASS；
- 运行时：XFCE 桌面截图（1280×800）与 `xfce4-session`/`xfwm4` PASS；中文显示/字体/输入法环境 PASS；
- 网络：DHCP `10.0.2.15/24`、默认路由、DNS、HTTP 200、HTTPS 200、QEMU HMP 断链恢复 PASS；
- 绑定：ISO SHA256、commit、manifest、报告哈希交叉验证 PASS。

## 5. NOT VERIFIED / BLOCKED

- GitHub Actions 云端 ISO 构建与上传：NOT VERIFIED（未触发）；
- 端到端中文拼音输入链：NOT VERIFIED（按键未证明送达 guest 图形终端，文件无目标中文片段）；
- 浏览器网页访问：NOT VERIFIED；
- 两次独立构建对比：NOT VERIFIED（只有一份 ISO）；
- S1–S4 供应链证据：BLOCKED（缺少真实 Release 签名/Packages 索引/DEB 哈希证据）；
- 物理硬件、Secure Boot、持久化：NOT VERIFIED。

## 6. 升级到 PASS / 发布就绪条件

1. 在 GitHub Actions 手动触发 `iso-build.yml`，保存 run URL、阶段 JSON、绑定报告与上传产物；
2. 用可观察输入通道完成中文端到端输入并逐字比对 UTF-8 文件；
3. 在浏览器内完成页面加载证据；
4. 在相同 commit/依赖下执行第二次独立构建并运行 `make repro-check`；
5. 取得真实 APT Release/Packages/DEB 哈希证据后重生成 manifest；
6. 经用户明确授权后再提交/推送、打 Tag、发布 Release。

## 7. 原则

没有真实证据的阶段不记为 PASS；CONDITIONAL PASS 与 NOT VERIFIED 不是生产发布许可。
