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
- LXOS-002 审计、架构、构建、QEMU、软件包审计、验收与构建说明文档。

### Changed

- 唯一版本源 `VERSION` 由 `0.1.0-dev` 升级为 `0.2.0-dev`；
- README 更新为 0.2 阶段状态；`build/README.md` 改为描述实际构建产物目录。

### Blocked

- 当前环境缺少 live-build、debootstrap、xorriso、mksquashfs、QEMU 与 OVMF；
  未执行真实 ISO 构建与启动测试，状态为 BLOCKED，详见验收报告。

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
- 本轮不构建 Debian 系统或 ISO，不发布正式版本。
