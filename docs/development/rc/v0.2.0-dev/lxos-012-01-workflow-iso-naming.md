# LXOS-012 ISO 命名强一致性与工作流闭环

## 权威命名 API（TASK-2）

由独立子任务完成，仅改动 `tools/lxos_meta.py`、`tools/artifact_manifest.py` 与新增
`tests/unit/test_iso_naming_consistency.py`：

* `iso_filename(root=None) -> str` 仍为权威命名入口：`lxos-<version>-amd64.iso`。
* 新增 `iso_filename_for(version, *, architecture=ARCHITECTURE)`，供下载后的产物按声明版本重建权威名称。
* 新增 `resolve_single_iso(root=None, *, explicit_name=None, iso_dir=None, version=None,
  architecture=ARCHITECTURE) -> Path` 与 `IsoResolutionError`：严格拒绝缺失、重复、符号链接、
  名称不符、路径逃逸与哈希不符。
* `artifact_manifest.py create/verify` 不再接受 glob/basename 兜底；只接受
  `build/iso/<权威名称>` 单一 ISO，`--expected-iso` 接受裸名、`iso/<name>`、`build/iso/<name>`
  或绝对路径，但只有权威名称能通过。定向测试 68 passed，ruff/format/mypy 通过。

## 工作流整改

* build-iso 新增 `Resolve authoritative ISO name and path` 步骤（`id: iso-path`），
  用 `lxos_meta.iso_filename` 解析名称并输出 `name` / `path=build/iso/<name>`。
* job outputs 新增 `iso_name`、`iso_path`，与 version/commit/short/date/evidence/final artifact 一起
  供 release-gate 作业消费。
* artifact-index 创建使用精确 `iso/${{ steps.iso-path.outputs.name }}` 与
  `iso/${{ steps.iso-path.outputs.name }}.sha256`，不再使用 `iso/*.iso` 通配。
* build-iso 自检加入 `--expected-iso "iso/${{ steps.iso-path.outputs.name }}"`。
* release-gate 下载核验使用 `--expected-iso "${{ needs.build-iso.outputs.iso_path }}"`；
  官方 Release Gate 使用 `--iso "${{ needs.build-iso.outputs.iso_path }}"`；最终 ISO 上传使用
  `needs.build-iso.outputs.iso_path` 及 `.sha256`。
* workflow 测试新增断言：release job 不含 `steps.meta.outputs`、不含 `build/iso/*.iso` 或
  `lxos-$(cat VERSION)-amd64.iso`，且 `--iso` / `--expected-iso` 使用权威输出。

## 真实验证

`pytest -q tests/build/test_ci_workflow.py` → **21 passed**；
PyYAML 解析 → jobs `['static-check','build-iso','release-gate']`，build 26 steps，release 10 steps。

## 风险

build-iso 作业中仍有历史残留：`make iso-runtime-test RUNTIME_ARGS="--iso build/iso/lxos-0.2.0-dev-amd64.iso ..."`
（约 502 行）。它不跨 Job、不参与最终发布上传路径，但属于命名硬编码残留，后续应改为权威输出。

结论：ISO 命名闭环代码 **PASS**；真实云端端到端 **NOT VERIFIED**。
