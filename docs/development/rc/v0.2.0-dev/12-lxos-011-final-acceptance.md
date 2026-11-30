# LXOS-011 最终专项验收报告

日期：2026-11-30。专项：Artifact 路径身份闭环、跨 Job 输出完整性、Protected Environment 真实验证、
云端 Release Gate 双路径执行与最终发布证据一致性。

## 1. 基线与交付

* 任务书基线代码提交：`e82fd36957f5e28752e52825ca9cf82329d65dff`（第十轮代码提交）。
* 实际审查基线 HEAD：`b0d2cb36e5b286d19b6f3515c991d6f8ac252695`（第十轮验收报告提交）。
* 本轮代码提交：`52cc83988fade91622eb7a7d5f4b17e78c13c04e`
  （`feat: LXOS-011 artifact identity closure and release gate path enforcement`）。
* 工作分支：`fix/lxos-011-artifact-release-gate-closure`，已推送，远端 SHA 一致。
* 未合并 `main`、未打标签、未发布。

基线真实检查：`pytest -q` 341 passed；ruff clean；mypy 22 source files clean；工作树干净。

## 2. 主要修改

### 2.1 新增工具

* `tools/artifact_manifest.py`
  * `create`：对 `<root>/build` 下的证据文件建立 build-prefix-stripped 清单，
    记录 artifact name、commit、version、architecture、run id/attempt、workflow、build id 与
    每个文件的 SHA256；拒绝重复、越界路径、符号链接、缺失文件。
  * `verify`：按 job 输出身份与 `--expected-iso` 严格复核下载后的证据集合，
    报告规范 `report_sha256`；仅 PASS 返回 0。
* `tools/environment_protection_verify.py`
  * 通过 `gh api` 读取 `lxos-release-gate` 环境的真实保护规则：必需审核人、
    deployment branch policy、当前 ref 是否允许、验证密钥是否只出现在受保护 job。
  * 404/403 分类为 NOT VERIFIED；报告不输出审核人姓名、分支模式或任何 secret。
* `tools/release_gate_path_probe.py`
  * 在两份隔离的临时树中执行路径 A（篡改 reproducibility verdict 后期望 BLOCKED）与
    路径 B（原始证据期望 RELEASE_READY）；记录双路径 exit code 与判定，不复制 stdout/stderr。
  * 报告含 `path_a`、`path_b`、`overall`、`report_sha256`，可执行真实 gate 或测试替身。

### 2.2 工作流

* `build-iso` 新增 job-level outputs：`version`、`commit`、`short`、`date`、
  `evidence_artifact`、`final_artifact`，消除 release-gate 中无效的 `steps.meta.outputs.*` 引用。
* 新增 `Create artifact identity index for cross-job handoff`：生成并自校验
  `build/release/artifact-index.json`，该文件随证据上传，供下游逐文件复核。
* `release-gate` 下载改为 `gh run download ... --name ${{ needs.build-iso.outputs.evidence_artifact }} --dir build`；
  删除重新计算 DATE、`downloaded/` 中转与 `cp -a downloaded/. .`。
* 下载后先运行 `artifact_manifest.py verify`，再执行双路径探针、正式 Release Gate、
  受保护环境核验、secret scan；全部成功才允许上传最终 ISO。
* 未使用 `continue-on-error`、`|| true` 或任何失败覆盖方式。

## 3. 真实上传路径与扫描覆盖

证据 artifact 上传路径（build 前缀保留在 artifact 内）：

```text
build/iso/*.iso
build/iso/*.sha256
build/iso/build-info.json
build/iso/package-manifest.json
build/iso/package-manifest.txt
build/iso/validation-report.json
build/iso/build-identity.json
build/iso/execution-evidence.json
build/iso/ci-metadata.json
build/iso/artifact-binding.json
build/iso/apt-provenance-verification.json
build/iso/canonical-qemu/reports/*.json
build/iso/runtime-evidence/runtime-evidence.json
build/iso/runtime-evidence/*.ppm
build/test/reports/stage-*.json
build/test/reports/states/*.json
build/test/reports/ci-stage-state-report.json
build/test/reports/ci-recovery-report.json
build/test/reports/ci-evidence-verification.json
build/test/reports/ci-acceptance-summary.json
build/test/reports/execution-verification.json
build/test/reports/upload-scan-build.json
build/release/build-environment.json
build/release/reproducibility.json
build/release/artifact-index.json
build/test/reports/qemu-*.log
!**/*.key
!**/attestation*
!**/.env*
!**/secret*
```

扫描覆盖：`artifact_secret_scan.py` 对 `build/iso`、`build/test/reports`、`build/release` 递归扫描，
含隐藏文件、二进制内容、符号链接逃逸与替换检测；扫描报告中兴文件名使用中性
`upload-scan-{static,build,release}.json`，避免自触发。

## 4. 验证与失败注入结果

### 4.1 自动化测试

* `pytest -q` → **418 passed in 25.46s**
* `ruff check src tests tools` → All checks passed
* `ruff format --check src tests tools` → 62 files already formatted
* `mypy` → Success, 25 source files
* `tools/doc_check.py` → Overall PASS
* `tools/project_check.py` → Overall PASS
* workflow PyYAML：`jobs = ['static-check', 'build-iso', 'release-gate']`，
  build-iso 25 steps，release-gate 10 steps。

### 4.2 失败注入 / 分类

* `tests/unit/test_artifact_manifest.py`：37 passed，覆盖重复、越界、符号链接、哈希不符、
  身份不符、额外文件、缺失 ISO、篡改 index。
* `tests/unit/test_environment_protection_verify.py`：26 passed，覆盖缺审核人、缺分支策略、
  当前 ref 不允许、404/403、verify key 隔离与报告脱敏。
* `tests/unit/test_release_gate_path_probe.py`：7 passed，覆盖 A 未阻断失败、B 非 READY 失败、
  缺失 reproducibility 时 NOT VERIFIED、stderr 中 secret 不被复制、canonical report hash。
* `tests/build/test_ci_workflow.py`：新增/扩展断言覆盖跨 Job outputs、下载路径、artifact verify、
  环境保护硬门禁、双路径探针与最终上传条件。

### 4.3 真实云端验证

* `gh api repos/yaoyongli1974-dotcom/lxos/environments/lxos-release-gate`
  → **HTTP 404 Not Found**，环境保护规则未配置。
* 本地真实运行 `environment_protection_verify.py` → **NOT_VERIFIED**，exit 1。
* `gh workflow run iso-build.yml --ref fix/lxos-011-artifact-release-gate-closure`
  → **HTTP 403: Resource not accessible by personal access token**（dispatches endpoint）。
* `gh run list --workflow iso-build.yml --branch fix/lxos-011-artifact-release-gate-closure`
  → 无输出，没有真实 Run ID、Job 结果或云端证据。
* 未补造云端运行结果，未把本地单元测试冒充云端双路径证据。

## 5. 未解决问题与发布风险

1. `lxos-release-gate` environment 在 GitHub 上尚不存在；必需审核人与部署分支策略未配置。
2. 当前 PAT 无 workflow dispatch 权限，无法触发真实云端 run；需具 `actions:write` 的 token
   或维护者手动触发。
3. 因此路径 A/B 只在隔离单元测试中执行，未在真实云端 job 中执行。
4. 独立验证信任根 `LXOS_ATTESTATION_VERIFY_KEY` 的真实隔离效果仍需云端 environment 配置后复核。
5. 在任何真实云端双路径证据取得前，不得发布、合并或宣称 RELEASE_READY。

## 6. 最终状态

| 项目 | 状态 |
| --- | --- |
| ARTIFACT_IDENTITY_CLOSURE | CONDITIONAL PASS |
| CROSS_JOB_OUTPUTS | PASS |
| ENVIRONMENT_PROTECTION | NOT VERIFIED |
| CLOUD_DUAL_PATH | NOT VERIFIED |
| RELEASE_GATE_ENFORCEMENT | PASS |
| SECRET_SCAN_ACCEPTANCE | CONDITIONAL PASS |
| OVERALL_RESULT | **CONDITIONAL PASS** |

结论：代码、自动化测试和本地失败注入通过；Artifact 身份闭环与跨 Job 输出缺陷已修复。
由于环境保护未配置且真实云端 workflow 无法触发，云端双路径与最终发布证据一致性仍为 NOT VERIFIED，
不具备发布条件。
