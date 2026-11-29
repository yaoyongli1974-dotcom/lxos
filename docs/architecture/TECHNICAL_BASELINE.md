# 技术基线

本文件记录已确认的技术选择及**当前实现状态**。记录选择不等于已完成构建或验证。

## 1. Debian 基线

| 项目 | 值 |
| --- | --- |
| 发行版 | Debian Stable 13 |
| 发行代号 | trixie |
| 官方支持状态 | 当前 stable（标准支持至 2028-08-09，LTS 至 2030-06-30） |
| 首次发布 / 最新更新 | 2025-08-09 / 13.8（2026-11-21） |
| 计划构建环境 | Debian Stable 13（trixie），后续在独立构建环境执行 |
| 系统包管理 | APT / Debian Packages，沿用上游仓库与签名机制 |
| 安全更新来源 | Debian 官方 security 仓库；具体套件名在构建专项任务中确认，本轮不修改 APT 配置 |
| 核实来源 | <https://www.debian.org/releases/>，访问日期 2026-11-29 |

宿主机实测为 Debian GNU/Linux 13 (trixie) 13.8、Python 3.13.5。以上信息经官方页面核实，非历史记忆推断。

## 2. CPU 架构

首发架构：`amd64 / x86_64`。ARM64 等架构暂不纳入 0.1 研发范围。

## 3. Desktop

第一阶段桌面基础：`XFCE`。具体版本由 Debian Stable 软件源决定，本轮不冻结版本号。

## 4. GUI 技术路线

建议路线：`GTK4` + Python + PyGObject。本轮不安装完整 GTK 桌面环境，不构建 GUI 应用。

## 5. 系统应用技术路线

- 普通系统应用：Python + GTK4；
- 高性能或安全边界严格的系统组件：Rust（按需求评估）；
- 禁止无需求地将所有模块重写为 Rust。

## 6. 系统服务

基础系统：`systemd`。系统服务采用最小权限，后续通过独立系统能力 API 实现；不允许 GUI 直接执行任意 root 命令。

## 7. 软件管理

- 系统软件：APT / Debian Packages；
- 桌面应用生态：Flatpak（后续阶段评估）；
- 本轮不开发包管理器、不修改 APT 配置。

## 8. ISO 构建路线

计划采用 `Debian Live Build`。本轮仅记录路线，不安装构建系统、不构建 ISO。

## 9. 安装器

候选：Debian Installer 定制、Calamares。本轮不冻结安装器。后续专项任务需验证 UEFI、BIOS（如确定支持）、自动/手动分区、安装失败恢复、首次启动、软件包兼容性与维护成本。

## 10. AI

AI 模型采用可插拔接口设计，初期不强制本地模型。AI 组件不得获得无约束 root 权限，系统操作须经 Capability API + Policy Engine（见 ADR-0005）。

## 11. 当前状态说明

本轮仅建立工程基线：Python 元信息、测试、工具链、CI 与文档。**尚未构建 Debian 系统、未定制桌面、未开发 GUI 应用、未构建 ISO、未实现 AI 助手。**
