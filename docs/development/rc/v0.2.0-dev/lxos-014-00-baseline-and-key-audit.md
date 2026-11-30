# LXOS-014 基线审计与发布密钥引用审查

日期：2026-11-30。基线实际 HEAD：`c09b876bacd070537c81e04ad91573c2841f2a60`（任务书写的 `b09d88f` 是上一轮修复 commit，非最新 HEAD）。分支：`fix/lxos-014-environment-key-zero-access`，从实际 HEAD 创建，未覆盖后续提交。

## 基线事实

* 创建分支前工作树干净，`git status --short` 为空。
* 近期提交：`c09b876`（cloud workflow PYTHONPATH + APT evidence flags）、`b09d88f`（scanner 目录误报修复）、`8e837f5`（release key boundary 加固）、`f39d242`（LXOS-013 最终报告）、`58ee435`（LXOS-013 代码）。
* 本任务只处理四项遗留：Environment 验证失败密钥零访问、GitHub API 最小权限与真实读取失败阻断、修复后云端 Path A/B、最终 ISO SHA256 独立校验。
* 不重复开发权威 ISO 命名、Artifact Manifest、Release Gate 核心逻辑、Artifact Secret Scanner。

## `LXOS_ATTESTATION_VERIFY_KEY` 引用审计（真实 grep）

* `.github/workflows/iso-build.yml`
  - 环境验证步骤注释附近 line ~931。
  - `Execute release gate blocking and success paths` 步骤 line ~982 注入 secret，line ~986-990 写入 `$RUNNER_TEMP` key 文件并设置 `trap` / `chmod 600`。
  - `Evaluate unified release gate` 步骤 line ~1005 注入 secret，line ~1009-1015 写入 key 文件。
  - `Scan release gate evidence for secrets` 步骤 line ~1031 注入 secret，line ~1036 用 `--secret-env LXOS_ATTESTATION_VERIFY_KEY`。
* `tools/environment_protection_verify.py`：常量 line 42、工作流 key-boundary 解析 line 267/283、workflow checks line 329/334。
* `tests/build/test_ci_workflow.py`：key-isolation 断言 line 140/142、env-before-key line 252。
* `tests/unit/test_environment_protection_verify.py`：inline WORKFLOW key hygiene line 37/43、negative tests line 181/199/238/459/581/589/618。

## 待整改点

1. 带 key 的 `release-secret-scan` 当前带 `if: always()`，在环境验证失败路径仍可能注入验证密钥；必须改为仅在 `success() && steps.env-protection.outcome == 'success'` 时运行。
2. 失败路径需要独立的、不注入 key 的 secret scan，用于上传非敏感证据。
3. GitHub Environment API 读取需要区分专用只读凭证与默认 token；401/403/404/timeout/malformed 均不得 PASS。
4. 最终 artifact 上传后必须下载并独立重算 SHA256，与源 ISO、`.sha256` sidecar、artifact index、commit/run/attempt 一致。

本轮修改由两个隔离子任务并行完成：workflow zero-access + final SHA256；environment API 最小权限 + 结构化状态。两者文件范围互不重叠，均不提交、不推送。
