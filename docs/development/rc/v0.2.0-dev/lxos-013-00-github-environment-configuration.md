# LXOS-013 GitHub Protected Environment 实际配置验证报告

## 真实平台查询结果

仓库：`yaoyongli1974-dotcom/lxos`；认证方式：`GH_TOKEN` PAT（`github_pat_...`，已脱敏）。

1. `gh api repos/yaoyongli1974-dotcom/lxos/environments/lxos-release-gate`
   → **HTTP 404 Not Found**。环境 `lxos-release-gate` 在远端实际不存在。
2. `gh api --method PUT repos/yaoyongli1974-dotcom/lxos/environments/lxos-release-gate
   -f wait_timer=0 -f reviewers='[]'
   -f deployment_branch_policy='{"protected_branches":true,"custom_branch_policies":false}' --silent`
   → **HTTP 403 Resource not accessible by personal access token**。当前 PAT 不具备仓库 Environment 管理权限。

## 结论

* Required Reviewers：**NOT VERIFIED**（无法读取或配置）。
* Deployment Branch Policy：**NOT VERIFIED**（无法读取或配置）。
* Allowed deploy branches：**NOT VERIFIED**（无法读取或配置）。
* 验证密钥是否只在真实生效环境中可用：**NOT VERIFIED**。

报告不包含审核人姓名、分支白名单内容或任何 secret 值。没有在 workflow YAML 中伪造环境规则，也没有把 API 403/404 当作 PASS。

待管理员执行：在 GitHub 仓库 Settings → Environments 创建 `lxos-release-gate`，添加 Required reviewers，配置 Deployment branches（main 与本项目允许的发布分支），并把 `LXOS_ATTESTATION_VERIFY_KEY` 仅绑定到该环境；随后用具有管理权限的 token 重新运行配置验证。

