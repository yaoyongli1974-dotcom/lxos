# LX OS OpenCode 项目规则

## 1. 项目定位

LX OS 是基于 Debian Stable 的自主 Linux 桌面操作系统项目。本轮（0.1）只建设研发工程基线，不开发桌面功能。

## 2. 技术路线

Debian Stable（当前 13 "trixie"）、amd64、XFCE、GTK4、Python、PyGObject、systemd、APT、Debian Packages、Debian Live Build（后续）、AI Capability API（后续）。

## 3. 研发原则

- 先审查，后修改；不重复开发；
- 模块化、最小依赖、轻量化；
- 安全优先、测试优先、兼容性优先；
- 不修改 Debian 核心包，除非任务明确授权；
- 系统操作必须通过安全接口，不使用任意 Root Shell；
- 不安装或修改宿主系统，不执行无必要的 sudo。

## 4. AI 执行规范

- 必须检查 Git 分支、HEAD 与工作区状态；
- 必须阅读相关文档，必须查找已有实现；
- 必须运行测试与 Lint，必须记录失败；
- 不得删除测试、不得自动 Push、不得自动 Release；
- 不得擅自扩大任务范围，不得虚报测试结果；
- 不得将 WARN 描述为 PASS，不得将计划功能描述为已实现。

## 5. 系统安全

- 最小权限；不提交密钥或私钥；
- 不允许不受控 Shell；系统服务权限明确；
- 高风险操作需要用户确认；
- 不允许 AI 直接执行危险系统操作。

## 6. 项目质量

- 每个功能必须有测试；
- 每个系统功能必须有错误处理；
- 每个配置修改必须有说明；
- 每个系统包必须有升级及卸载策略；
- 每个系统服务必须审查权限；
- 每个发布版本必须有测试报告。

## 7. 常用命令

```sh
make install-dev
make lint
make format-check
make typecheck
make test
make project-check
make doc-check
make check
```

## 8. 禁止事项

未经明确批准禁止：Git Push、创建 Release、修改远程仓库、创建正式 Tag、删除分支、Force Push、重写历史、上传制品、构建 ISO。
