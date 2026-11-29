# services/ — 系统服务目录

## 当前用途

预留给 systemd 服务与最小权限系统能力接口的实现。本轮不创建任何服务单元或守护进程。

## 后续内容

- systemd unit 文件；
- 系统能力 API（Capability API）与策略引擎实现；
- 操作审计与用户确认机制。

## 当前状态

未实现。本轮不允许 GUI 或 AI 直接执行任意 root 命令；相关设计见 `docs/architecture/ADR/ADR-0005.md`。

## 实现阶段

AI 助手与安全能力接口专项任务（0.6 之后）。
