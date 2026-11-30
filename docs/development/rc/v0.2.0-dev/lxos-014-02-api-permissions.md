# LXOS-014 GitHub Environment API 最小权限闭环

## 真实 API 观测（未回显任何 token/secret）

* `gh api repos/yaoyongli1974-dotcom/lxos/environments/lxos-release-gate`：在用户完成环境配置后 GET 成功。
* 真实配置摘要：`protection_rules` 含 `branch_policy`、`required_reviewers`、`wait_timer`；
  `deployment_branch_policy` 为 `custom_branch_policies: true`、`protected_branches: false`。
* `GH_ENV_READ_TOKEN` 未配置，因此本轮真实读操作使用默认 `GITHUB_TOKEN`，报告中的
  `api_permission_source` 为 `DEFAULT_GITHUB_TOKEN`，不是专用最小读凭据。

## 代码整改

`tools/environment_protection_verify.py`：

* 优先读取 `GH_ENV_READ_TOKEN` 作为专用最小读凭据；仅以子进程环境变量传给 `gh`，不进命令行、不进报告。
* 新增脱敏 `api_permission_source`：`DEDICATED_READ_CREDENTIAL` / `DEFAULT_GITHUB_TOKEN`。
* 新增顶层 `api_status`：`ok/401/403/404/timeout/malformed/unavailable`，纳入 canonical `report_sha256`。
* 401/403/404/timeout/malformed JSON 一律 NOT VERIFIED；403 既不 PASS 也不 FAIL。
* 结构化校验 required reviewers 与 custom branch policy；缺 reviewer/分支名单保持 NOT VERIFIED。
* 报告绑定 repo/environment/workflow/commit/run_id/run_attempt/ref，不记录 token、reviewer 身份或分支模式明细。

## 验证

环境 API 子任务 68 passed；全量 pytest 523 passed；ruff/format/mypy 全通过。

## 结论

API_PERMISSION_ACCEPTANCE：**CONDITIONAL PASS**。代码支持专用最小读凭据且真实 GET 成功，
但本轮未配置 `GH_ENV_READ_TOKEN`，专用最小凭据边界未真实启用。
