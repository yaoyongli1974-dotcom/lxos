# LXOS-009 最终验收报告（CI 认证密钥 / 证据硬阻断 / HMAC 信任根 / 云端 CI）

日期：2026-11-30。
分支：`fix/lxos-009-attestation-security`。
代码提交：`a01c93d`（`feat: LXOS-009 attestation key isolation and hard release blocking`），已推送到远端同名分支。
未合并 `main`，未打标签，未发布。

## 1. 真实基线与缺陷

基线 HEAD：`9b18b6af054063838fdd462d0dc39954dcfa233f`（LXOS-008），基线 `pytest -q` 293 passed，
ruff/mypy 全部通过。审计发现的真实缺陷：

1. `.github/workflows/iso-build.yml` 的 Build ISO 步骤把 `$LXOS_ATTESTATION_KEY` 写入
   `build/test/reports/attestation.key`，而该目录属于诊断日志上传路径。
2. `finalize_rc` 被保存但 `verify_rc` 被忽略，验证失败可能被构建成功状态覆盖。
3. 没有结构化执行验证报告、真实退出码与失败原因分类。
4. Release Gate 完全信任构建作业自报结果，未独立验证 HMAC 平台认证。
5. 上传前没有密钥泄露扫描，artifact 路径没有显式密钥排除规则。

## 2. 本轮实现

* **TASK-1 密钥零泄露（P0）**：新增 `tools/artifact_secret_scan.py`，递归扫描所有上传根目录，
  检测隐藏凭据文件、疑似密钥文件名、私钥块、GitHub PAT、AWS key、精确环境变量密钥值与逃逸符号链接，
  报告中绝不输出密钥明文。工作流改用 `$RUNNER_TEMP/lxos-attestation-sign.key`、
  `umask 077`、`chmod 600`、`trap` 清理；所有上传步骤必须通过 `secret-scan` 且排除
  `*.key / attestation* / .env* / secret*`。
* **TASK-2 证据验证失败硬阻断（P0）**：执行证据模块新增失败分类、结构化验证报告、
  真实 `finalize_rc` / `verify_rc`、canonical `report_sha256`；CLI `verify` 写入报告并对任一非零退出码
  返回失败。工作流新增 `build_execution_verification` 阶段与状态转移，最终构建退出码取第一个非零结果。
* **TASK-3 HMAC 信任根隔离（P1）**：构建作业仅持有签名密钥 `LXOS_ATTESTATION_KEY`；
  Release Gate 作业仅持有独立验证密钥 `LXOS_ATTESTATION_VERIFY_KEY`，使用 `RUNNER_TEMP` 临时文件、
  `umask 077`、`trap` 清理，并通过 `--attestation-key` 独立重验执行证据，
  不使用构建作业自报结论。无独立密钥 → NOT VERIFIED，错误密钥/篡改声明 → FAIL。
* **TASK-4 真实云端 CI**：工作流仍为 `workflow_dispatch` 手动触发，未添加 push 触发器。

## 3. 真实历史泄露审计

真实命令输出：

* `git log --oneline -S 'attestation.key' -- .github/workflows/iso-build.yml`
  → `9b18b6a feat: LXOS-008 trust boundary, failure classification and CI recovery`。
* `git show 9b18b6a:.github/workflows/iso-build.yml` 第 296–303 行确认旧代码把
  `$LXOS_ATTESTATION_KEY` 写入 `build/test/reports/attestation.key`，该文件位于上传目录中。

**处置要求**：无法证明该密钥曾在真实 run 中配置，也无法证明历史 artifact 中不含密钥值，因此不得假设安全。
若任何历史 run 配置过 `LXOS_ATTESTATION_KEY`，必须立即轮换该密钥，并隔离/删除历史 artifact 与诊断日志。
本轮代码已消除新写入路径并在上传前强制扫描。

## 4. 真实验证输出

* `pytest -q`：**316 passed in 22.66s**。
* `ruff check src tests tools`：All checks passed。
* `ruff format --check src tests tools`：56 files already formatted。
* `mypy`：Success，22 source files。
* `tools/doc_check.py` / `tools/project_check.py`：Overall PASS。
* PyYAML 解析：jobs `['static-check', 'build-iso', 'release-gate']`，build-iso 24 steps。
* 失败注入测试覆盖：密钥泄露、逃逸符号链接、ISO/log/manifest 缺失或篡改、commit 不一致、
  错误 HMAC key、无独立验证 key、`finalize_rc`/`verify_rc` 非零、证据报告缺失。
* 云端触发尝试：`gh workflow run iso-build.yml --ref fix/lxos-009-attestation-security`
  返回 `HTTP 403: Resource not accessible by personal access token`。当前 PAT 无 `actions:write`，
  且工作流只支持 `workflow_dispatch`，没有产生真实 GitHub Actions run。
  未取得 Run ID、job 状态或云端证据，不以本地测试冒充云端通过。

## 5. 最终状态（仅 PASS / CONDITIONAL PASS / FAIL / NOT VERIFIED）

| 项目 | 状态 | 依据 |
| --- | --- | --- |
| CODE_ACCEPTANCE | PASS | 四个专项代码均已实现；ruff/format/mypy/doc/project 全通过 |
| SECRET_LEAKAGE_ACCEPTANCE | CONDITIONAL PASS | 新代码零密钥写入上传路径且扫描测试通过；但 LXOS-008 存在历史泄露路径，必须轮换/隔离历史密钥与 artifact，且无真实云端运行证明 |
| EVIDENCE_FAILURE_BLOCKING | PASS | 真实退出码、失败分类、结构化报告与硬阻断测试通过；无未阻断失败 |
| HMAC_TRUST_ISOLATION | NOT VERIFIED | 代码隔离与错误密钥拒绝已测试，但真实独立验证密钥未在云端 run 中配置与验证 |
| CLOUD_CI_ACCEPTANCE | NOT VERIFIED | `gh workflow run` 返回 HTTP 403，未产生真实云端 run |
| OVERALL_RESULT | CONDITIONAL PASS | 代码与自动化测试通过；无确认的密钥泄露、未阻断失败或认证误接受；但真实云端 CI 与独立信任根未验证，不具备发布条件 |

## 6. 结论与建议

**不允许发布或合并**。代码层面完成了密钥隔离、上传前扫描、证据失败硬阻断与独立验签路径，
但真实云端 CI 因 token 权限不足未能触发，独立信任根也没有真实运行证据。
请先：

1. 轮换 `LXOS_ATTESTATION_KEY` 并隔离/清理历史 artifacts（若曾配置过该 secret）。
2. 使用具有 `actions:write` 权限的 token 或由维护者手动触发 `workflow_dispatch`。
3. 在云端配置独立的 `LXOS_ATTESTATION_VERIFY_KEY`，确认 Release Gate 真正独立验签通过。

完成以上三项并取得真实云端证据后，方可重新评估发布。
