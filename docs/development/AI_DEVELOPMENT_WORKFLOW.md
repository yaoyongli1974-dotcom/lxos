# AI 辅助开发规范

## 1. AI 使用原则

AI 是研发助手，不替代质量门禁。

AI 可以：分析代码、设计架构、编写代码、生成测试、分析失败、编写文档、审查依赖、分析安全问题、生成技术任务书。

AI 不得：

- 自行扩大任务范围或擅自修改架构基线；
- 删除测试、隐藏 CI 失败、降低质量门禁；
- 绕过权限或执行无授权的系统操作；
- 自动部署系统、修改宿主系统、推送代码、创建 Release 或正式 Tag；
- 将私密信息上传至第三方模型。

## 2. AI 执行流程

```text
用户任务 → 读取项目规则 → 审查现有代码 → 确认工作区 → 检查已有功能
        → 提出实施方案 → 执行开发 → 运行测试 → 运行 CI 对应检查
        → 审查变更 → 生成交付报告 → 等待用户确认
```

## 3. 防重复开发规则

执行前必须搜索：当前模块、相似功能、已有 API、已有测试、已有工具、已有配置。
不得因任务书要求某功能而忽略现有实现；已有功能应保留并完善，而非重复建设。

## 4. Git 与分支规范

推荐分支（初期不强制复杂 Git Flow）：

```text
main
  ├── feature/project-foundation
  ├── feature/debian-build
  ├── feature/desktop-customization
  ├── feature/lx-settings
  ├── fix/*
  └── ci/*
```

可选分支前缀：`feature/*`、`fix/*`、`docs/*`、`ci/*`、`release/*`；`develop` 按需启用。

Commit 采用 Conventional Commits：

```text
feat: add LX OS project metadata
fix: correct project version parsing
docs: update development guide
ci: add GitHub Actions pipeline
test: add project metadata tests
refactor: simplify project checker
build: improve Python package configuration
security: tighten CI permissions
```

要求：单一目的、不提交构建产物/缓存/密钥/个人配置/大型临时文件/ISO/系统日志。

未经用户明确批准，AI 不执行：Git Push、创建 Release、修改远程仓库设置、删除分支、修改 Git 历史、Force Push、创建正式 Tag。

## 5. 任务交付报告模板

每次专项开发必须输出：

```text
任务名称
任务编号
执行基线
当前 Commit
变更文件
新增文件
删除文件
架构变更
依赖变更
安全影响
测试结果
CI 结果
未完成事项
已知问题
风险
回滚方案
是否建议合并
```

## 6. 项目规则文件

OpenCode 专项规则见 `.opencode/rules/lx-os-development.md`。质量门禁见 `docs/development/QUALITY_GATES.md`。
