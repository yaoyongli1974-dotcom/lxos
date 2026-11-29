# 安全基线

## 1. 原则

- 最小权限：进程与服务只拥有完成任务所需权限；
- 不信任输入：系统接口校验参数与边界；
- 安全默认：默认关闭不必要服务与端口；
- 可审计：敏感操作记录日志并脱敏。

## 2. 机密信息

- 不提交密钥、Token、私钥、`.env`；
- `.gitignore` 覆盖 `.env*`、`.pem`、`.key`、`.p12`、`.pfx`（保留 `.env.example`）；
- pre-commit 使用 `detect-private-key` 与本地 `.env` 拦截规则；
- CI 不打印敏感变量，本轮不使用任何 Secret。

## 3. 供应链

- 开发依赖来源固定为 PyPI，版本范围声明在 `pyproject.toml`；
- 运行时无第三方依赖；
- CI 缓存只缓存下载包，不参与结果正确性；
- 依赖变更需在 PR 中说明；扫描误报需分析后处理，忽略规则必须写明原因；
- GitHub Actions 当前使用版本标签引用，Commit SHA 固定列为后续加固项。

## 4. CI 权限

全局 `permissions: contents: read`。本轮 CI 不发布 Release、不上传制品、不修改仓库、不创建 Tag。

## 5. 系统能力与 AI

AI 不直接拥有 root 权限；系统操作经 Capability API + Policy Engine，高风险操作需用户确认并审计（ADR-0005）。

## 6. 当前状态

本轮建立的是工程安全基线：权限、机密、依赖与 CI 配置。系统级安全（服务权限、防火墙、审计、安全更新）尚未实现。漏洞报告流程见根目录 `SECURITY.md`。
