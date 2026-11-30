# LXOS-013 最终 Artifact SHA256 一致性验证

## 代码级闭环

* 最终上传只使用权威 ISO 路径 `${{ needs.build-iso.outputs.iso_path }}` 及同名 `.sha256`，不再使用 `build/iso/*.iso` / `*.sha256` glob。
* `artifact_manifest` 严格校验 build 前缀剥离后的路径、ISO 文件名、符号链接、重复文件、缺失文件与哈希。
* Release Gate 在最终上传前必须使用 `--iso` 显式 ISO 路径校验哈希；双路径探针同样基于真实 worktree 与真实报告。
* workflow 测试覆盖最终上传使用权威路径、无 glob、无硬编码版本名、所有门禁成功才上传。

## 真实验证边界

云端 workflow dispatch 仍返回 HTTP 403（PAT 缺少 `actions:write`），没有真实 Run ID / Attempt / Job / artifact，
因此无法下载最终发布的 ISO，也无法把上传产物 SHA256 与源 ISO、manifest、上传 sidecar 做三方比对。

结论：FINAL_ISO_SHA256_CONSISTENCY **NOT VERIFIED**。本地代码级闭环为 PASS，但不能替代真实云端 artifact 验证。
