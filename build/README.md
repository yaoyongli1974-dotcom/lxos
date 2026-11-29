# build/ — 系统构建产物目录

## 当前用途

本目录存放 LX OS 0.2 的**构建输出与测试产物**，而不是 live-build 配置本身（配置位于
`config/live-build/`）。`.gitignore` 忽略本目录下的所有产物，仅保留 `README.md` 和
`.gitkeep` 纳入版本控制。**任何 ISO、镜像、日志或报告都不得提交到 Git。**

## 目录约定

- `build/iso/`：规范命名的 ISO、`*.sha256`、`build-info.json`、软件包清单与验证报告；
- `build/test/qemu/`：QEMU 串口日志与临时状态；
- `build/test/screenshots/`：桌面/中文environment截图（若测试可用）；
- `build/test/reports/`：QEMU 各阶段测试报告 JSON。

## 清理

只使用 `make iso-clean` 或 `scripts/build/lxos-clean-build` 清理。该脚本只接受固定的、
位于 `${REPO_ROOT}/build` 内的路径，并通过 realpath 校验，绝不接受用户提供的删除路径。

## 当前状态

构建管线已实现，但**实际 ISO 构建在当前工作环境为 BLOCKED**：缺少 `lb`、
`debootstrap`、`xorriso`、`mksquashfs` 等工具，且任务禁止静默修改宿主机。
详见 `docs/development/rc/LXOS-002-ACCEPTANCE-REPORT.md`。

## 相关文档

- `config/live-build/README.md` — live-build 配置说明；
- `docs/development/LXOS-002-BUILD-GUIDE.md` — 构建步骤与依赖；
- `docs/development/LXOS-002-QEMU-TEST-GUIDE.md` — QEMU/UEFI 测试。
