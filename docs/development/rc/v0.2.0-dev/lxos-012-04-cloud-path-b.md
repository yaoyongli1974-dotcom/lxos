# LXOS-012 云端 Path B（真实成功路径）验收

## 真实云端状态

* `gh workflow run iso-build.yml --ref fix/lxos-012-release-gate-cloud-closure` → **HTTP 403
  Resource not accessible by personal access token**（workflow dispatches 端点）。
* `gh run list --workflow iso-build.yml --branch fix/lxos-012-release-gate-cloud-closure`
  → 无输出，没有 Run ID、没有 Job 结果、没有 artifact。

因此没有真实云端 Path B 执行证据，也没有 `RELEASE_READY` 云端报告或最终 ISO artifact。

## 不应被误认为云端证据的内容

* `tools/release_gate_path_probe.py` 的单元测试使用本地 stub gate，只能证明工具逻辑，不能替代云端运行。
* 本地 pytest 通过不能等同云端验收通过。
* 受保护环境 `lxos-release-gate` GET 404、PUT 403，验证密钥真实隔离也无法在云端证明。

## 工作流中的 Path B 设计（未执行）

Path B 在 release-gate 作业中执行：下载 build-iso 的证据 artifact → `artifact_manifest verify` →
`release_gate_path_probe` 的 B 路径 → 带独立验证密钥的官方 Release Gate（必须 `RELEASE_READY`）→
受保护环境核验 → 密钥扫描 → 仅在所有门禁成功后上传最终 ISO。

结论：CLOUD_PATH_B **NOT VERIFIED**。

