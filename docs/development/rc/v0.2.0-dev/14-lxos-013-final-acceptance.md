# LXOS-013 最终验收报告

## 基线与提交

* 基线 HEAD：`91d656ef344356dc9262cf24f1bd02daafde2e66`（`main` 与 `origin/main` 一致，工作树干净）。
* 功能分支：`fix/lxos-013-environment-trust-release-acceptance`。
* 代码提交：`58ee435590ffb9b62d0d9e130638e9e3250e4ea1`
  （`feat: LXOS-013 environment trust boundary and release key isolation`，11 files）。
* 未合并、未打标签、未发布。

## 关键修改

1. `tools/environment_protection_verify.py`：报告新增脱敏绑定字段 `repo/environment/workflow/commit/run_id/run_attempt`，CLI 支持 `--commit/--run-id/--run-attempt` 与 `GITHUB_SHA/GITHUB_RUN_ID/GITHUB_RUN_ATTEMPT` 回退；canonical hash 覆盖绑定；不输出审核人/分支模式/密钥。
2. `.github/workflows/iso-build.yml`：release-gate 作业中 `env-protection` 移到 **所有使用验证密钥的步骤之前**；运行时 ISO 与最终上传均改用 `lxos_meta` 权威路径，去除硬编码版本名与 `*.iso/*.sha256` glob；保持无 `continue-on-error` / `|| true`，最终上传仍需全部门禁成功。
3. 测试：环境验证器新增 14 个绑定/泄漏/回退测试（共 40 passed）；workflow 新增环境与密钥顺序、ISO 路径、无 glob、最终上传门禁测试（共 25 passed）。原有测试全部保留。

## 真实验证结果

* `pytest -q`：**490 passed in 29.05s**。
* `ruff check src tests tools`：All checks passed。
* `mypy`：Success，25 source files。
* `doc_check.py` / `project_check.py`：Overall PASS。
* Workflow PyYAML 解析：3 jobs；release-gate 步骤顺序为
  `Checkout → Set up Python → env-protection → Download → artifact-verify → path-probe → release-gate → release-secret-scan → Upload reports → Upload final ISO`。
  环境保护验证确实先于任何验证密钥使用。

## 本地继续加固补充

后续本地加固新增 `release_key_boundary` 检查：环境验证必须先于任何发布验证密钥使用，且密钥临时文件
必须使用 `$RUNNER_TEMP`、`umask`、`trap` 与 `chmod 600`；缺失或顺序错误一律 FAIL/NOT VERIFIED。
全部原有测试保留，新增用例后环境验证测试 44 passed、全量 pytest 490 passed。详见
`lxos-013-07-local-hardening.md`。该项为代码/测试层 PASS，不代表云端或平台配置 PASS。

## 平台与云端 blocker（真实 API 输出）

* `gh api repos/yaoyongli1974-dotcom/lxos/environments/lxos-release-gate` → **HTTP 404**，环境不存在。
* `gh api --method PUT .../environments/lxos-release-gate ...` → **HTTP 403**，当前 PAT 无环境管理权限。
* `gh workflow run iso-build.yml --ref fix/lxos-013-environment-trust-release-acceptance` → **HTTP 403**，PAT 无 `actions:write`；`gh run list` 无输出，无 Run ID/Attempt/Job/artifact。

因此 Required Reviewers、Deployment Branch Policy、验证密钥仅在实际环境保护环境可用、云端 Path A/B、最终 Artifact SHA256 下载比对均无法真实验证。未伪造任何环境配置、审批、云端 Run 或报告。

## 最终状态

| 项目 | 状态 |
| --- | --- |
| CODE_ACCEPTANCE | PASS |
| ENVIRONMENT_PROTECTION | NOT VERIFIED |
| RELEASE_KEY_ISOLATION | CONDITIONAL PASS |
| ISO_PATH_CONSISTENCY | PASS |
| CLOUD_PATH_A | NOT VERIFIED |
| CLOUD_PATH_B | NOT VERIFIED |
| FINAL_ISO_SHA256_CONSISTENCY | NOT VERIFIED |
| TEST_ACCEPTANCE | PASS |
| OVERALL_RESULT | **CONDITIONAL PASS** |

## 发布结论

不具备发布条件。需管理员配置 `lxos-release-gate` 环境的 Required Reviewers、Deployment Branch Policy 与允许分支，并配置独立验证密钥；还需具备 `actions:write` 的 token 或维护者手动触发真实云端 Path A/B，取得 Run ID/Attempt/artifact 并完成 SHA256 下载比对后，方可重新评估。推送地址：`git@github.com:yaoyongli1974-dotcom/lxos.git`，分支 `fix/lxos-013-environment-trust-release-acceptance`。

## 真实云端运行诊断与修复（补充）

* 真实手动 run #2：`46375671055`，attempt 1，event `workflow_dispatch`，head `b09d88f981a53f5c5231e5bb510f21bcade74e7c`，URL https://github.com/yaoyongli1974-dotcom/lxos/actions/runs/46375671055。static-check 已 PASS（含密钥扫描），但 build-iso 在 `Resolve authoritative ISO name and path` 失败。
* 根因：workflow python one-liner 使用 `from lxos_meta import ...`，但云端 shell 没有 `PYTHONPATH=tools`，报 `ModuleNotFoundError: No module named 'lxos_meta'`。
* 级联问题：APT provenance 阶段把第二个证据路径作为裸位置参数传给 `ci_stage_status.py`，报 `unrecognized arguments`。
* 已修复：顶层 `env` 增加 `PYTHONPATH: tools`；APT 步骤改为两个独立的 `--evidence` 参数；新增 workflow 回归测试。全量门禁：pytest 493 passed，ruff/format/mypy/doc/project PASS。
* 旧 run #1 `46373731064` 因环境审批与 Wait timer 卡住，已经审批/取消后释放并发槽；旧 run 使用修复前 commit，失败不构成有效云端证据。
* 因此真实云端 Path A/B、最终 Artifact SHA256 仍未取得，相关状态维持 NOT VERIFIED；修复后需重新手动触发 ISO Build workflow。
