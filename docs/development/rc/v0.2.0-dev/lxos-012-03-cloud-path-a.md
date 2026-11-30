# LXOS-012 云端 Path A（无效证据 → RELEASE_BLOCKED）

## 真实执行记录

* 命令：`gh workflow run iso-build.yml --ref fix/lxos-012-release-gate-cloud-closure`
* 结果：`could not create workflow dispatch event: HTTP 403: Resource not accessible by personal access token`
  （GitHub Actions dispatches endpoint），exit 1。
* `gh run list --workflow iso-build.yml --branch fix/lxos-012-release-gate-cloud-closure`
  → 无输出；没有真实 Run ID、Job 状态或 artifact。

因此没有云端 Path A 的真实执行证据，不能宣称 Path A 已在 GitHub Actions 中验证。

## 本地自动化证据（不等于云端验收）

`tests/unit/test_release_gate_path_probe.py` 使用真实 gate 脚本与隔离证据树验证：
Path A 把 `reproducibility.json` 的 verdict 改为 `NOT_REPRODUCIBLE` 并重算报告哈希后，
gate 必须非零退出且报告 `overall == RELEASE_BLOCKED`。该测试属于本地代码验证，
不能替代云端运行。

## 结论

CLOUD_PATH_A：**NOT VERIFIED**。需要具有 `actions:write` 的 token 或维护者手动触发后补录真实 Run ID。
