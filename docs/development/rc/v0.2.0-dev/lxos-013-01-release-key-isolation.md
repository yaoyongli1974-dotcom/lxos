# LXOS-013 发布密钥隔离验证报告

## 真实配置边界

* `LXOS_ATTESTATION_VERIFY_KEY` 只在 `release-gate` 作业引用；`build-iso` 作业只持有签名密钥
  `LXOS_ATTESTATION_KEY`。`tools/environment_protection_verify.py::_workflow_checks()` 对 verify key
  泄漏到 build job 判定 FAIL。
* Release Gate 作业声明 `environment: lxos-release-gate`；验证密钥来自该环境，
  写入 `$RUNNER_TEMP` 临时文件，`umask 077`、`chmod 600`、`trap` 清理；不进入日志、
  artifacts、报告或缓存；上传路径排除 `*.key / attestation* / .env* / secret*`。
* 本轮将环境保护核验步骤移动到 release-gate 作业的第 3 步（Checkout、Setup Python 之后），
  在任何使用验证密钥的步骤（Path A/B 探针、统一 Release Gate）之前；
  环境核验失败即 `set -euo pipefail` 硬失败，后续用钥步骤不会执行，最终 ISO 上传也不会执行。
* 工作流中不存在 `continue-on-error`、`|| true` 或跳过门禁的表达；最终上传要求
  artifact-verify、path-probe、release-gate、env-protection、secret-scan 全部 success。

## 平台证据状态

真实 GitHub API：环境 `lxos-release-gate` GET 为 404（不存在），尝试创建/配置为 403（PAT 无管理权限）。
因此无法证明该环境真实存在、Required Reviewers 生效、部署分支策略生效，也无法证明 verify key
仅能从该有效环境获得。RELEASE_KEY_ISOLATION 的平台配置层面为 **NOT VERIFIED**；
代码与工作流约束层面为 PASS。不得用 YAML 或本地测试替代平台配置证据。

## 自动化验证

`tests/build/test_ci_workflow.py` 新增/保留用例覆盖：环境核验早于首个用钥步骤、
verify key 不出现在 build job、无错误吞没、最终上传全门禁条件。
环境验证工具侧保留 26 个原有用例并新增绑定/边界用例（见最终门禁结果）。

结论：KEY_ACCESS_BOUNDARY_CODE PASS / KEY_ACCESS_BOUNDARY_PLATFORM NOT VERIFIED。
