# 贡献规范

## 1. 开始之前

阅读 [README.md](README.md)、[编码规范](docs/development/CODING_STANDARDS.md)、[测试规范](docs/development/TESTING.md)、[AI 开发规范](docs/development/AI_DEVELOPMENT_WORKFLOW.md) 与 [行为准则](CODE_OF_CONDUCT.md)。

每个专项任务应有任务书或 Issue；先搜索已有实现，避免重复开发。

## 2. 开发环境

```sh
python3 -m venv .venv
. .venv/bin/activate
make install-dev
```

## 3. 提交前检查

```sh
make check
make pre-commit
```

`make check` 必须通过；不得删除测试、降低门禁或用 `continue-on-error` 隐藏失败。

## 4. Commit 规范

采用 Conventional Commits：`feat:`、`fix:`、`docs:`、`ci:`、`test:`、`refactor:`、`build:`、`security:`。每个 Commit 尽量单一目的。

禁止提交：密钥、Token、私钥、`.env`、缓存、构建产物、ISO、系统日志、未授权二进制文件与个人配置。

## 5. Pull Request

使用仓库 PR 模板，说明变更目的、范围、风险、测试与回滚方式；通过 CI 后再请求审查。禁止无关改动与秘密信息。

## 6. 安全

漏洞请勿公开提交 Issue，按 [SECURITY.md](SECURITY.md) 的流程私下报告。

## 7. 许可证

项目许可证待所有者确认；贡献即表示同意在项目最终确定的许可证下使用，且不声称拥有上游 Debian 组件的版权。
