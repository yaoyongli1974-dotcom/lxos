# LXOS-012 最终验收报告

日期：2026-11-30。基线分支 `fix/lxos-011-artifact-release-gate-closure`，实际基线 HEAD
`b02e3d51ef0c87d62ac667febb73a92d11630a98`（任务书写的 `e82fd36` 是 LXOS-010 代码提交）。
本轮分支 `fix/lxos-012-release-gate-cloud-closure`。代码提交
`138c6bebd96b46373dd54538bf20a5cc5463fdf9`（16 files，2097 insertions / 213 deletions）。

## 1. 专项整改摘要

* **双路径探针真实执行修复**：旧探针把证据复制到无 `.git` 的临时目录，Release Gate 的 worktree 检查只能得到
  `dirty=unknown`，Path B 永远无法达到 `RELEASE_READY`。现已改为创建真实 detached git worktree
  （`git worktree add --detach`），在隔离 worktree 内运行真实 `release_gate.py`，
  通过 `--verification-root` 与 `--worktree-expectation isolated` 绑定 HEAD/commit，
  仅排除折叠的未跟踪 `?? build/` 证据副本，不放宽任何检查；证据声明的 source commit 本地缺失时 fail-closed。
* **ISO 命名强一致**：`lxos_meta.py` 新增 `iso_filename_for()` 与 `resolve_single_iso()`；
  `artifact_manifest` 严格拒绝缺失/重复/符号链接/错名/错路径/哈希不符；
  workflow 所有跨 Job 的 `--iso` / `--expected-iso` 与最终上传路径均使用
  `needs.build-iso.outputs.iso_path` / `iso_name`，不再拼接或 glob。
* **Protected Environment**：workflow 已声明 `environment: lxos-release-gate`，验证密钥只在 release-gate
  作业读取并写入 `$RUNNER_TEMP`；配置核验工具通过 `gh api` 输出脱敏报告。
* **Release Gate 核心逻辑**：保留第十一轮全部门禁；新增隔离 worktree 校验模式，不允许布尔绕过；
  `--iso` 未显式提供时 ISO 哈希结论保持 NOT VERIFIED。

## 2. 修改文件与关键函数

* `tools/release_gate.py`：`evaluate_gate(..., verification_root, worktree_expectation, verification_evidence_prefix)`；
  `WORKTREE_ISOLATED`；`--verification-root` / `--worktree-expectation` CLI。
* `tools/release_gate_path_probe.py`：真实 detached worktree、真实 gate 子进程、报告真实性校验、
  脱敏 stdout/stderr 摘要、schema 2、新增 `--source-repo` 与 test-only `--gate-script`。
* `tools/lxos_meta.py`：`iso_filename_for()`、`resolve_single_iso()`、`IsoResolutionError`。
* `tools/artifact_manifest.py`：严格单 ISO 与 build-relative 权威路径校验。
* `.github/workflows/iso-build.yml`：`iso-path` 步骤、job outputs、跨 Job 权威 ISO 路径、
  artifact index、双路径探针步骤、受保护环境硬门禁、最终上传多门禁。
* 测试：`test_release_gate.py`、`test_release_gate_path_probe.py`、`test_artifact_manifest.py`、
  新增 `test_iso_naming_consistency.py`、`test_ci_workflow.py` 扩展。

## 3. 真实验证结果

* `pytest -q`：**467 passed in 28.68s**（含真实 worktree 双路径测试、ISO 命名一致性测试）。
* `ruff check src tests tools`：All checks passed。
* `ruff format --check`：全部文件已格式化。
* `mypy`：Success，25 source files。
* `tools/doc_check.py`：Overall PASS；`tools/project_check.py`：Overall PASS。
* workflow PyYAML：jobs `['static-check','build-iso','release-gate']`，build 26 steps，release 10 steps。
* workflow 专项测试：**21 passed**，断言不存在跨 Job 的 ISO glob/拼接，必须使用权威 outputs。

报告清单：

* `lxos-012-00-baseline-and-code.md`
* `lxos-012-01-workflow-iso-naming.md`
* `lxos-012-02-environment-protection.md`
* `lxos-012-03-cloud-path-a.md`
* `lxos-012-04-cloud-path-b.md`
* `lxos-012-05-iso-sha-consistency.md`
* `lxos-012-06-dual-path-tests.md`
* `13-lxos-012-final-acceptance.md`（本文件）

## 4. 真实云端与环境保护结果（未伪造）

* `gh api repos/yaoyongli1974-dotcom/lxos/environments/lxos-release-gate` → **HTTP 404**：
  `lxos-release-gate` 环境尚不存在。
* `gh api --method PUT ...` 配置 required reviewers / deployment branch policy → **HTTP 403**：
  当前 PAT 没有环境管理权限。
* `gh workflow run iso-build.yml --ref fix/lxos-012-release-gate-cloud-closure` → **HTTP 403**：
  PAT 无 `actions:write`，无法触发 workflow；`gh run list` 无输出，没有真实 Run ID、Job 结果或 artifact。
* 本地双路径探针使用真实 worktree 与真实 gate 子进程，但这是本地自动化验证，不是云端验收证据。

## 5. 未解决风险

1. `lxos-release-gate` 环境未创建/未配置必需审核人与部署分支策略，验证密钥隔离无法真实验收。
2. 云端 workflow 未实际运行，Path A/Path B 与最终上传 ISO 的 SHA256 一致性没有云端证据。
3. workflow 中预存的 `iso-runtime-test RUNTIME_ARGS="--iso build/iso/lxos-0.2.0-dev-amd64.iso ..."`
   是早期硬编码残留；虽不在跨 Job 发布路径上，仍建议后续统一改为权威 ISO 输出。
4. 使用浅克隆时，探针必须能取到证据声明的 source commit，否则按设计 fail-closed。

## 6. 最终状态

| 项目 | 状态 |
| --- | --- |
| CODE_ACCEPTANCE | PASS |
| DUAL_PATH_TEST_ACCEPTANCE | PASS |
| ISO_NAMING_ACCEPTANCE | PASS |
| RELEASE_GATE_ENFORCEMENT | PASS |
| ENVIRONMENT_PROTECTION | NOT VERIFIED |
| CLOUD_PATH_A | NOT VERIFIED |
| CLOUD_PATH_B | NOT VERIFIED |
| FINAL_ISO_SHA256_CONSISTENCY | NOT VERIFIED |
| OVERALL_RESULT | **CONDITIONAL PASS** |

## 7. 发布结论

不具备发布条件。代码与本地真实 worktree 双路径自动化验证通过，但环境保护未配置、云端双路径未执行、最终 ISO
SHA256 一致性没有真实 artifact 证据。必须由仓库管理员配置受保护环境与必需审核人，并使用具备 `actions:write`
的 token 或维护者手动触发完整 workflow 后，才能重新评估发布。
