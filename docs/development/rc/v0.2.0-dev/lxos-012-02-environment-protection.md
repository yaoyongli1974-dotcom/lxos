# LXOS-012 Protected Environment 配置闭环（脱敏报告）

## 真实 API 输出

* `gh auth status`：通过 `GH_TOKEN`（PAT `github_pat_...`）登录。
* `gh api repos/yaoyongli1974-dotcom/lxos/environments/lxos-release-gate`
  → **HTTP 404 Not Found**：环境尚不存在。
* `gh api --method PUT repos/yaoyongli1974-dotcom/lxos/environments/lxos-release-gate
  -f wait_timer=0 -f reviewers='[]'
  -f deployment_branch_policy='{"protected_branches":true,"custom_branch_policies":false}'`
  → **HTTP 403 Resource not accessible by personal access token**：当前 PAT 无环境管理权限。

因此无法真实配置必需审核人与部署分支策略，也无法证明验证密钥仅在该受保护环境中可用。

## 工具与工作流行为

* `tools/environment_protection_verify.py` 通过 `gh api` 查询环境 JSON，检查必需审核人、
  deployment branch policy、当前 ref 是否被允许以及 workflow 中验证密钥隔离；
  404/403 分类为 NOT VERIFIED；报告不输出审核人姓名、分支模式或任何密钥。
* `iso-build.yml` 的 release-gate 作业声明 `environment: lxos-release-gate`，验证密钥只在该作业中通过
  `secrets.LXOS_ATTESTATION_VERIFY_KEY` 读取并写入 `$RUNNER_TEMP` 临时文件；build-iso 作业不包含该 secret。
* `Verify protected environment configuration` 步骤使用 `set -euo pipefail` 硬失败；
  未配置或不满足保护要求时 release-gate 作业失败，最终 ISO 上传被阻断。

## 结论

ENVIRONMENT_PROTECTION：**NOT VERIFIED**。未伪造配置，未降级门禁。需要仓库管理员配置环境、必需审核人与分支策略后重跑。

