# 变更日志

本文件记录 LX OS 的版本变更。格式遵循 Keep a Changelog 思想，版本号遵循 [发布策略](docs/product/RELEASE_POLICY.md)。

## [Unreleased] — 0.2.0-dev

### Added

- Debian 13 trixie amd64 Live Build 配置与五份经核实的软件包清单；
- XFCE + LightDM 自动登录、zh_CN.UTF-8/Noto CJK/Fcitx5、NetworkManager、PipeWire；
- `noroot username=lxos` 安全 Live 用户、Debian 身份保留与 `/etc/lxos-release`；
- 构建/清理/校验/元数据脚本、`iso_check.py`、`build_info.py`、`package_manifest.py`；
- 六个 `tests/build/` 测试文件与一个集成测试；
- Makefile 七个 ISO 目标、CI 扩展、手动触发的 ISO 构建工作流；
- LXOS-002 审计、架构、构建、QEMU、软件包审计、验收与构建说明文档；
- LXOS-003 真实性整改：`boot_status.py`、`ci_stage_status.py`、`package_provenance.py`；
- 分阶段 QEMU 启动证据模型、xorriso ISO 结构检查、真实/静态 Live Build 配置分离、
  CI 阶段证据落盘与 10 份 LXOS-003 验收/证据报告；
- LXOS-004 真实性整改：S0-S4 供应链证据阶梯、El Torito 引导目录校验、QEMU 运行时探针、
  `artifact_binding.py` 产物关联、畸形 stage JSON/commit 交叉验证，以及 7 份 LXOS-004 证据报告。
- LXOS-005 专项：CI 身份与阶段生命周期（schema `lxos-ci-stage-2`）、强身份 `build-info`、
  `reproducibility_check.py`、`chinese_e2e_probe.py`、网络 HTTP/HTTPS/断链恢复探针、
  APT DEB 哈希证据接线，以及 `docs/development/rc/LXOS-005/` 证据报告。

### Changed

- 唯一版本源 `VERSION` 由 `0.1.0-dev` 升级为 `0.2.0-dev`；
- README 更新为 0.2 阶段状态；`build/README.md` 改为描述实际构建产物目录；
- `iso_check.py` 由原始字节标记扫描改为 xorriso ISO9660 文件列表证据；
- `package_manifest.py` 不再默认宣称官方来源，改为基于 APT 证据判定，缺省为 `unknown`；
- QEMU 启动结果不再由进程启动冒充，改为 `qemu_process`/`uefi_boot`/`bootloader`/`kernel_boot`/`live_system` 五阶段独立判定；
- Makefile 新增 `iso-static-check`，`iso-config-check` 改为需要 `lb` 的真实配置检查；CI 以阶段证据文件判定状态；
- `iso_check.py` 把 EFI 引导镜像与 El Torito 引导项分离为独立决定性检查，不再复用同一文件路径；
- `ci_stage_status.py` 将必需 stage 扩展为 12 项，畸形 JSON 与 commit 不一致记为 FAIL，摘要非 PASS 退出非 0；
- README/CHANGELOG 与 LXOS-002/003 报告中的过期提交状态、测试数量、GRUB 版本与无效 `lb version` 已更正；
- `build_info.py` 默认生成强身份文档（commit/dirty/ISO SHA256/manifest SHA256 + CI 身份），并尊重 `SOURCE_DATE_EPOCH`；
- `ci_stage_status.py` 记录 CI 身份、生命周期起止时间、原子写入，禁止 CONDITIONAL PASS 作为 stage 状态。

### Verified

- 在用户明确授权安装缺失组件后，已生成真实 ISO：`build/iso/lxos-0.2.0-dev-amd64.iso`，
  1137246208 字节，SHA256 `f8e9754d11c5bf4b6cf6c896f3c588c7d2162e78cc37021e07366c8d9ecd1752`；
- 真实 `xorriso` 结构验证 PASS：296 文件、EFI/GRUB/kernel/initrd/SquashFS 齐全，
  SquashFS 有效 4.0 超级块，`/etc/lxos-release` 身份 PASS，包清单 981 包；
- 真实 QEMU/UEFI 五阶段启动 PASS：固件、GRUB、内核 6.12.118、Live 登录提示均有串口证据；
  报告见 `build/iso/validation-report.json` 与 `build/iso/canonical-qemu/reports/qemu-iso.json`。
- LXOS-004 真实运行证据：QEMU monitor `screendump` 取得 1280×800 XFCE 桌面截图；
  `locale`/`fc-match`/fcitx 环境变量证明中文环境；DHCP `10.0.2.15/24`、默认路由与 DNS 证明网络；
  `artifact_binding.py` 关联 ISO、commit 与全部报告哈希，Overall PASS。

### Blocked / NOT VERIFIED

- GitHub Actions 尚未实际运行；端到端中文拼音输入（键入→候选→选字→保存重开）仍未取证；
- 两次独立 ISO 构建对比未执行，可复现性为 NOT VERIFIED；浏览器网页访问未取证；
- 真实包来源证据不足，981 个包保持 `unknown`，没有声明任何 `verified`；
- LXOS-003/004 整改已提交并推送至 `origin/main`（最新 `5804478...`），LXOS-005 保留本地未提交，未打 Tag 或发布 Release。详见
  [LXOS-002 验收报告](docs/development/rc/LXOS-002-ACCEPTANCE-REPORT.md) 与
  [LXOS-003 整改验收总报告](docs/development/rc/LXOS-003/00-LXOS-003-MASTER-ACCEPTANCE.md)。

## [0.1.0-dev] — 初始基线

### Added

- 项目标准目录结构与各目录用途说明；
- 唯一版本源 `VERSION` 与 `src/lx_os/project_info.py` 元信息接口；
- pytest、Ruff、mypy、pre-commit、Makefile 本地工具链；
- 只读工程工具：项目自检、文档一致性检查、包元数据验证；
- GitHub Actions CI 工作流与 Issue / PR 模板；
- 产品、架构（含 6 份 ADR）、开发、设计、构建、安全、发布与硬件文档；
- `SECURITY.md`、`CONTRIBUTING.md`、`CODE_OF_CONDUCT.md` 与本变更日志。

### Changed

- 无（初始基线）。

### Removed

- 无。

### Notes

- 许可证待项目所有者确认；
- 本轮不构建 Debian 系统或 ISO，不发布正式版本；
- LXOS-003 最终判定为 **PASS**（技术改造与真实启动验证通过），但 ISO 发布准备状态仍为
  NOT READY：交互式运行时取证、GitHub Actions 真实运行与用户授权发布尚未完成。
