# 04 — LXOS-004 CI 构建验证

## 状态

工作流代码/结构：**PASS**；GitHub Actions 真实云端运行：**NOT VERIFIED**。

## 改动

`.github/workflows/iso-build.yml`：

- `workflow_dispatch` 手动触发、`permissions: contents: read`、无自动 release/tag/push；
- 修正无效 `lb version` 为 `lb --version`；
- 新增 `Live desktop, Chinese and network runtime evidence` 步骤，调用 `make iso-runtime-test`，从 `runtime-evidence.json` 映射 `desktop_runtime`、`chinese_runtime`、`network_runtime` 三个 stage；
- 最终上传门控要求 `iso-validation`、`qemu-test`、`runtime-evidence`、`artifact-integrity` 全部 success；产物保留 30 天；
- 验收摘要传 `--commit "${{ github.sha }}"`，做 commit 交叉验证。

`tools/ci_stage_status.py`：

- `DEFAULT_REQUIRED` 扩展为 12 个 stage（含三个 runtime 与 `stage_evidence_integrity`）；
- 畸形 `stage-*.json` 不再静默跳过，而是生成 FAIL 的 `stage_evidence_integrity`；
- `stage_status()` 校验 `git_commit`，不一致即 FAIL；
- 摘要非 PASS 时 CLI 退出 1；Markdown 标题改为 LXOS-004；
- 增加 `report_sha256` 关联的 Artifact Binding 由 `make artifact-bind` 执行。

## 本地验证

- YAML `safe_load`：PASS；
- `tests/unit/test_ci_stage_status.py` + `tests/build/test_ci_workflow.py`：17 passed（畸形 JSON、commit mismatch、非 PASS 退出、门控、保留期、runtime 接线、无 `lb version`）；
- 完整门禁：117 passed。

## 未验证

未手动触发 GitHub Actions；没有 run URL、云端 stage JSON、云端产物。不得把工作流结构 PASS 写成 Actions 真实构建 PASS。
