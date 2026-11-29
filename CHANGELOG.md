# 变更日志

本文件记录 LX OS 的版本变更。格式遵循 Keep a Changelog 思想，版本号遵循 [发布策略](docs/product/RELEASE_POLICY.md)。

## [Unreleased] — 0.1.0-dev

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
