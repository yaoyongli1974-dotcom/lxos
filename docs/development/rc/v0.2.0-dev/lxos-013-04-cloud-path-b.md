# LXOS-013 云端 Path B 执行报告

## 真实验证结果

* `gh workflow run iso-build.yml --ref fix/lxos-013-environment-trust-release-acceptance`
  → `HTTP 403: Resource not accessible by personal access token`（dispatches 端点，缺少 `actions:write`）。
* `gh run list --workflow iso-build.yml --branch fix/lxos-013-environment-trust-release-acceptance`
  → 无输出；没有 Run ID、Run Attempt、Job 结果、artifact 或发布证据。
* 因此 Path B 的 `RELEASE_READY`、最终 ISO artifact 上传与下载 SHA256 一致性均未在真实云端执行。

## 证据边界

本地 `tests/unit/test_release_gate_path_probe.py` 中的 Path B 用例只证明探针代码在本地真实 worktree 中能调用 Release Gate，
**不是**云端验收证据；静态 YAML 检查也不能替代真实 workflow run。

未创建、未补造任何 Run ID、Job 日志、artifact 或发布成功报告。

## 结论

CLOUD_PATH_B：**NOT VERIFIED**。需要具有 `actions:write` 的 token 或维护者手动触发 `iso-build.yml`，并保存真实 Run ID/Attempt/Job/Artifact 后再评估。
