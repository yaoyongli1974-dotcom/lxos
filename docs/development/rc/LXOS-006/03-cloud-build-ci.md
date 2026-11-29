# P0-3 GitHub Actions 云构建

## 实现（`.github/workflows/iso-build.yml`）

工作流保持 `workflow_dispatch` 手动触发、最小权限、无 push / tag / release。本轮改动：

* 顶层 `env`：`CI_STATES_DIR=build/test/reports/states`、
  `LXOS_BUILD_ID=${{ github.run_id }}-a${{ github.run_attempt }}-${{ github.sha }}`，
  保证每次 attempt 的 build id 唯一，并直接进入冻结身份。
* ISO 构建步骤调用 `./scripts/build/lxos-build-iso --with-sudo --build-id "$LXOS_BUILD_ID"`。
* 每个阶段先 `ci_stage_status.py start`（PENDING→RUNNING），随后 `pass / fail / skip`
  写终态，状态文件落在 `CI_STATES_DIR`。
* 新增步骤：APT 溯源证据完整性审计、生命周期状态完整性检查、云端 CI 身份元数据落盘
  （`build/iso/ci-metadata.json`：`GITHUB_*`、runner、source commit、ISO SHA256）。
* 绑定步骤传入 `--identity build/iso/build-identity.json --ci-metadata build/iso/ci-metadata.json`。
* 上传产物扩充到 build-identity.json、ci-metadata.json、apt-provenance-verification.json、
  状态文件与 ci-stage-state-report.json。
* 未新增任何 `git push`、`git tag`、release 或写权限。

## 验证状态

| 项 | 状态 |
| --- | --- |
|工作流 YAML 解析 | PASS（本地 PyYAML 解析成功） |
| CI 契约 / 权限测试（`test_ci_workflow.py` 7 项） | PASS |
| 真实 GitHub Actions 云端运行 | **NOT VERIFIED** |

原因：本会话是本地环境，没有 `GITHUB_ACTIONS` / `GITHUB_RUN_ID` 等 Actions 变量；`gh` 与 token 虽可用，
但触发真实构建需要先把本轮未提交改动推送到远端，这违反“NO auto-push”硬性约束。因此不伪造云端
run id、run attempt 或 PASS；云构建必须在改动被审阅并提交后由维护者手动触发 `workflow_dispatch`。
