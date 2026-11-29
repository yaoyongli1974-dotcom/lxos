# LXOS-005 云端 CI 真实性报告

## 1. 结论

| 项目 | 状态 |
|---|---|
| 工作流代码/阶段生命周期改造 | PASS |
| 本地证据链生成 | PASS |
| GitHub Actions 真实运行 | **NOT VERIFIED** |

本地 PASS 不等于云端运行 PASS。本报告不把静态 YAML 校验或本地脚本执行描述为云端构建成功。

## 2. 已实现的身份采集

`.github/workflows/iso-build.yml` 在 `Acceptance summary` 步骤向 `tools/ci_stage_status.py summary` 传入：

- `GITHUB_REPOSITORY`
- `GITHUB_WORKFLOW`
- `GITHUB_RUN_ID`
- `GITHUB_RUN_NUMBER`
- `GITHUB_RUN_ATTEMPT`
- `GITHUB_SHA`
- `GITHUB_REF`
- `GITHUB_EVENT_NAME`
- `GITHUB_ACTOR`
- `GITHUB_JOB`
- `RUNNER_OS`
- `RUNNER_ARCH`

`tools/ci_stage_status.py` 的 `parse_ci_environment()` 接受 `KEY=VALUE`；未显式传入时直接读取进程环境中的 GitHub 变量。每个 stage 文档都写入 `ci_environment` 与 `build_type`（`cloud` / `local`），本地调用不会出现误标为云端。

## 3. 阶段生命周期

`write_stage()` 使用 schema `lxos-ci-stage-2`，包含：

- `stage_id`、`stage_name`
- `started_at`、`finished_at`、`duration_seconds`
- `lifecycle_state`、`legal_transitions`
- `status`、`evidence_method`、`evidence_files`、`error_summary`
- `commit_sha`、`ci_environment`、`build_type`

写入使用临时文件 + `os.replace()` 原子替换；写入失败直接退出非零。`SKIP` 必须带 `error_summary` 原因，`BLOCKED` 必须带证据。`CONDITIONAL PASS` 被明确拒绝作为 stage 状态。

`load_stages()` 会把损坏 JSON、缺失证据文件、未结束的运行中阶段、无原因的 SKIP、无证据的 BLOCKED 汇总为 `stage_evidence_integrity = FAIL`。重复 stage 不再静默覆盖为成功。

## 4. 门禁与产物

- 最终上传门控要求 `iso-validation`、`qemu-test`、`runtime-evidence`、`artifact-integrity`、`artifact-binding` 全部 `success`。
- 摘要步骤使用 `--result` 映射步骤 outcome，`--commit "${{ github.sha }}"` 做跨阶段 commit 严格比对；任一阶段非 PASS 时摘要退出 1。
- 产物名包含 `r${run_id}-a${run_attempt}`；保留期 30 天。
- 上传内容包含 `artifact-binding.json`、`canonical-qemu` 报告、`runtime-evidence` JSON/PPM 与全部 stage JSON。
- `make artifact-bind` 已接入 CI，产物身份绑定不再是本地独有步骤。

## 5. 未验证项

GitHub Actions 从未在本任务中实际触发。`docs/development/rc/LXOS-004/04-CI-VALIDATION.md` 中的云端状态同样仅为代码与本地结构验证。若要升级为 PASS，需由用户明确授权后在 GitHub 上手动触发 `workflow_dispatch`，保存 run URL、12 个 stage JSON、绑定报告与上传产物。

@997@