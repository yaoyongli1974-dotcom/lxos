# LXOS-012 基线审计与代码整改

日期：2026-11-30。基线分支 `fix/lxos-011-artifact-release-gate-closure`，
实际 HEAD `b02e3d51ef0c87d62ac667febb73a92d11630a98`（任务书写的 `e82fd36` 是代码提交，
最终 HEAD 含 LXOS-011 验收报告提交）。工作树干净，`origin` 一致。
基线门禁：`pytest -q` 418 passed，ruff clean，mypy 25 files clean。
创建分支 `fix/lxos-012-release-gate-cloud-closure`，HEAD 未改动。

## 真实发现

1. Path B 探针在临时 `build/` 树中运行 Release Gate，而 Git 工作树检查仍指向原始仓库，
   导致即便证据完整也无法 RELEASE_READY；修复需通过隔离 git worktree 或经验证洁净根，
   不得跳过/弱化工作树检查。
2. ISO 命名在跨 Job 步骤中存在拼接与 glob：`build/iso/*.iso`、
   `build/iso/${{ needs.build-iso.outputs.version }}-amd64.iso`（缺 `lxos-` 前缀）等。
3. Protected Environment `lxos-release-gate` 真实不存在：GET 404；PUT 配置 403（PAT 无管理权限）。
4. 云端 dispatch 403（PAT 无 `actions:write`），没有真实 Run ID。

## 整改

* `tools/lxos_meta.py`、`tools/artifact_manifest.py`：新增权威命名 API
  `iso_filename_for()`、`resolve_single_iso()`、`IsoResolutionError`，严格拒绝缺失/重复/符号链接/错误名/错误路径。
* `tools/release_gate_path_probe.py`、`tools/release_gate.py`：由独立子任务修复探针临时根与工作树检查冲突，
  不得绕过任何检查。
* `.github/workflows/iso-build.yml`：见 `lxos-012-01-workflow-iso-naming.md`。

本轮不重复开发 Secret Scanner、Manifest、身份绑定与 Release Gate 核心逻辑。
