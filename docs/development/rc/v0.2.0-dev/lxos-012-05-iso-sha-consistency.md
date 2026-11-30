# LXOS-012 最终 Artifact ISO SHA256 一致性

## 验证目标

最终上传 ISO 的 SHA256 必须等于 Release Gate 已验证 ISO 的 SHA256；两者都由权威命名
`lxos-<version>-amd64.iso` 解析，禁止 workflow 拼接或 glob 猜测。

## 代码层闭环

* `tools/lxos_meta.py` 提供 `iso_filename_for(version, architecture=ARCHITECTURE)` 与
  `resolve_single_iso(...)`；缺文件、多文件、符号链接、名称/路径不符均失败。
* `tools/artifact_manifest.py` 的 `create`/`verify` 严格校验单一权威 ISO 名称与哈希；
  workflow 中 artifact-index 与最终上传均引用 `needs.build-iso.outputs.iso_path` /
  `.sha256`，不再使用 `build/iso/*.iso` 拼接或 glob。
* Release Gate 和 artifact-verify 的 `--iso` / `--expected-iso` 都使用跨 Job 传递的权威路径。

## 真实验证状态

由于云端 workflow dispatch 返回 HTTP 403，没有真实 GitHub Actions Run ID、Job 结果或最终 artifact，
无法取得真实上传 ISO 与其 SHA256 sidecar。本项不得用本地单测替代。

FINAL_ISO_SHA256_CONSISTENCY：**NOT VERIFIED**。

需要在具备 `actions:write` 权限的环境中真实执行 Path B，下载最终 artifact，重新计算 SHA256 并与
Release Gate 报告及 `.sha256` sidecar 逐字节比对后重新评估。
