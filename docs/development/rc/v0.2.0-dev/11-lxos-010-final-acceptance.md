# LXOS-010 最终验收报告

日期：2026-11-30。

## 1. 基线与提交

* 任务书基线 SHA：`a01c93d751eab6edcd8d4cbeb8bd402030c195d7`（LXOS-009 代码提交）。
* **实际审计基线**：`dd8b725383d34f3a1b0aa0063d5680f16b42634c`（LXOS-009 最终报告提交），
  分支 `fix/lxos-009-attestation-security`，工作树干净，远端一致。本轮以真实 HEAD 为准。
* 新分支：`fix/lxos-010-release-gate-enforcement`。
* 本轮代码最终 SHA：`e82fd36957f5e28752e52825ca9cf82329d65dff`
  （`feat: LXOS-010 un bypassable secret scan and release gate enforcement`，8 files）。
* 未修改 `main`，未合并，未打标签，未发布；用户仅授权提交并推送本功能分支。

## 2. 修改文件与关键函数/行为

| 文件 | 关键改动 |
| --- | --- |
| `tools/artifact_secret_scan.py` | `scan_upload_paths(..., self_report=None)` 改为只豁免精确输出路径；新增 `scan_and_verify()`、`_fingerprint()`、`_scan_content()`、`_error_report()`；原始字节 + 解码文本双扫描；隐藏/嵌套/特殊文件与符号链接逃逸检测；扫描后指纹复核（`file replaced after scan`）；`main()` 捕获异常并写 FAIL 报告，返回 1 |
| `tests/unit/test_artifact_secret_scan.py` | 新增嵌套同名报告带密钥、隐藏文件、符号链接逃逸、二进制密钥、替换后复核、扫描器异常、精确自身报告豁免、干净 PASS 等用例（21 passed） |
| `tools/build_execution_evidence.py` | 新增 `TRUST_BOUNDARIES`，明确 build signing / independent verification / release authorization 三类边界；`build_verification_report()` 与 failure report 携带该边界 |
| `tools/release_gate.py` | 新增 `_file_sha256()`；`evaluate_gate(..., expected_commit, expected_workflow)` 增加 `release.expected_commit`、`release.expected_workflow`、`release.iso_hash`，对账证据锚点并实际重算 ISO 哈希；CLI 增加 `--iso/--expected-commit/--expected-workflow`；报告携带 `trust_boundaries` |
| `tests/unit/test_release_gate.py` | 增加 commit/workflow 不匹配、ISO 篡改、上下文缺失、信任边界显式化等失败注入用例 |
| `tests/unit/test_build_execution_evidence.py` | 增加信任边界显式隔离测试 |
| `tests/build/test_ci_workflow.py` | 新增 YAML 感知强制门禁测试：所有 upload 步骤必须由 secret-scan 成功门控；release gate 无 `continue-on-error`/`|| true` 且 `exit "$gate_rc"`；最终 ISO 上传依赖 gate 成功；验证密钥不出现在 build job；上传排除模式；扫描报告文件名不得含 secret/key/token 等敏感词 |
| `.github/workflows/iso-build.yml` | 三处扫描（static/build/release）；所有上传步骤受扫描门禁约束；release-gate 受保护 `environment: lxos-release-gate` 约束且失败即失败；最终 ISO 仅在 RELEASE_READY 后上传；证据 artifact 与最终 ISO artifact 分离；扫描报告改用中性文件名 `upload-scan-{static,build,release}.json` |

## 3. 真实上传路径与扫描覆盖

上传步骤共 5 处，全部 `if` 条件包含对应 `secret-scan.outcome == 'success'`：

1. static-check：`build/test/reports/stage-*.json`、`upload-scan-static.json`。
2. build-iso 证据 artifact：`build/iso/*.iso`、`*.sha256`、`build-info.json`、`package-manifest.json/.txt`、
   `validation-report.json`、`build-identity.json`、`execution-evidence.json`、`ci-metadata.json`、
   `artifact-binding.json`、`apt-provenance-verification.json`、`canonical-qemu/reports/*.json`、
   `runtime-evidence/*.json/*.ppm`、`stage-*.json`、`states/*.json`、`ci-stage-state-report.json`、
   `ci-recovery-report.json`、`ci-evidence-verification.json`、`ci-acceptance-summary.json`、
   `execution-verification.json`、`upload-scan-build.json`、`build-environment.json`、
   `reproducibility.json`、`qemu-*.log`。
3. build-iso 诊断：`build/iso/build.log`、`build/test/reports/`（整目录）。
4. release gate 报告：`build/release/release-gate.json`、`upload-scan-release.json`。
5. 最终 ISO：`build/iso/*.iso`、`*.sha256`、`build-info.json`、`package-manifest.json`、
   `validation-report.json`、`build-identity.json`、`execution-evidence.json`、
   `artifact-binding.json`、`release-gate.json`。

全部上传路径均带排除：`!**/*.key`、`!**/attestation*`、`!**/.env*`、`!**/secret*`。

扫描根：

* static：`build/test/reports`。
* build：`build/iso`、`build/test/reports`、`build/release`。
* release：`build/iso`、`build/test/reports`、`build/release`。

扫描器自身报告采用中性文件名，避免被下一轮扫描按“secret/key”文件名规则误判；子任务已验证：
旧命名 `artifact-secret-scan.json` / `static-secret-scan.json` 会让 release 扫描 FAIL，因此本轮已改名。
精确 `--output` 文件豁免，其他同名文件（含符号链接）仍被检测。

## 4. 绕过与失败注入测试结果

* `tests/unit/test_artifact_secret_scan.py`：**21 passed**。覆盖：嵌套同名报告带密钥被检出、隐藏文件密钥、
  符号链接逃逸、二进制原始字节密钥、扫描中文件替换、扫描器异常 → FAIL、精确自身报告豁免、干净 PASS、
  GitHub PAT/AWS key/私钥块模式、密钥值不写入报告。
* `tests/build/test_ci_workflow.py`：YAML 解析 jobs 为 `['static-check','build-iso','release-gate']`，
  build-iso 24 steps，release-gate 7 steps，environment `{'name':'lxos-release-gate'}`；
  上传门禁、无错误吞没、信任根隔离、文件名中性化测试全部通过。
* `tests/unit/test_release_gate.py`：commit/workflow 不匹配 → BLOCKED，ISO 被篡改 → BLOCKED，
  上下文缺失 → NOT VERIFIED，非零 finalize/verify rc → BLOCKED，错误 HMAC key → BLOCKED，
  篡改声明 → BLOCKED；最终 ISO 上传条件与 gate 成功绑定。
* 上述三个安全相关测试文件合计 **73 passed**。

## 5. 全量自动化验证

* `pytest -q`：**341 passed in 24.50s**。
* `ruff check src tests tools`：All checks passed。
* `ruff format --check src tests tools`：56 files already formatted。
* `mypy`：Success: no issues found in 22 source files。
* `tools/doc_check.py`：Overall PASS。
* `tools/project_check.py`：Overall PASS。

未删除测试、未降低断言、未屏蔽错误；所有失败通过修复代码或诚实报告解决。

## 6. 信任根配置与权限边界

* `build-iso` job 仅持签名密钥 `LXOS_ATTESTATION_KEY`，写入 `$RUNNER_TEMP` 并用 `umask 077` +
  `trap rm` + `chmod 600` 保护；不具备验证密钥。
* `release-gate` job 仅持独立验证密钥 `LXOS_ATTESTATION_VERIFY_KEY`，且绑定
  `environment: lxos-release-gate`。仓库管理员仍需在 GitHub UI 配置 required reviewers 与
  deployment branch policy；未配置时，普通分支改动仍可能读取该 secret，此风险当前无法自动验证。
* `TRUST_BOUNDARIES` 明确记录三类边界各自 proves / does_not_prove；Release Gate 独立验签，
  不采信 build job 自报通过。普通 build job 源码中不存在 `LXOS_ATTESTATION_VERIFY_KEY` 引用（已测试）。

## 7. 真实云端 CI 结果

* 分支已推送：`git ls-remote origin refs/heads/fix/lxos-010-release-gate-enforcement` =
  `e82fd36957f5e28752e52825ca9cf82329d65dff`。
* 触发命令：`gh workflow run iso-build.yml --ref fix/lxos-010-release-gate-enforcement`。
* 真实返回：`could not create workflow dispatch event: HTTP 403: Resource not accessible by personal access token`
  （`.../actions/workflows/434602967/dispatches`）。
* `gh run list --workflow iso-build.yml --branch fix/lxos-010-release-gate-enforcement` 无输出。
* **真实 Run ID：无；Job 结果：无。** 未生成或伪造任何云端运行证据。

## 8. 未解决问题与发布风险

1. 当前 PAT 缺少 `actions:write`，无法触发 `workflow_dispatch`；需有权限 token 或维护者手动触发。
2. `lxos-release-gate` 环境的 required reviewers 与 branch policy 尚未在 GitHub UI 验证/配置；
   独立验证信任根的真实性因此 NOT VERIFIED。
3. 无真实云端 run，无法证明上传门禁在实际 GitHub Actions 中生效；SECRET_SCAN 与
   ARTIFACT_UPLOAD_SECURITY 只能记为 CONDITIONAL PASS。
4. LXOS-009 历史审计发现：若历史 run 曾配置 `LXOS_ATTESTATION_KEY`，旧代码曾把密钥写入上传诊断目录；
   必须轮换密钥并隔离/删除历史 artifacts，不能假设安全。
5. 代码层面 RELEASE_READY 才允许最终 ISO artifact 上传；但因无真实证据，不能发布或合并。

## 9. 最终状态

| 项目 | 状态 |
| --- | --- |
| SECRET_SCAN_ACCEPTANCE | CONDITIONAL PASS |
| ARTIFACT_UPLOAD_SECURITY | CONDITIONAL PASS |
| RELEASE_GATE_ENFORCEMENT | PASS |
| TRUST_ROOT_ISOLATION | NOT VERIFIED |
| CLOUD_CI_ACCEPTANCE | NOT VERIFIED |
| OVERALL_RESULT | **CONDITIONAL PASS** |

结论：代码、自动化与失败注入层面通过，无绕过扫描、无 Release Gate 错误吞没、无验证密钥下沉到 build job。
真实云端门禁与独立信任根尚未取得运行证据，不具备发布条件。
