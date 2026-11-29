# packaging/ — DEB 包源码目录

## 当前用途

预留给自研系统组件的 Debian 打包源码（`debian/control`、`rules`、`changelog` 等）。本轮不添加任何真实包定义，避免创建未经验证的系统包。

## 后续内容

- 各系统应用的 `debian/` 目录；
- 系统服务单元与 maintainer scripts；
- 包拆分、升级与卸载策略（见 `docs/architecture/ADR/ADR-0004.md`）。

## 当前状态

未实现。本轮不开发、不构建 DEB 包。

## 实现阶段

0.4 System Apps 及后续专项任务。
