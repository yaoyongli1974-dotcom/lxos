# LXOS-013 ISO 路径强一致性报告

## 代码级整改

* `iso-build.yml` 中所有跨 Job 与发布相关 ISO 引用统一使用 `lxos_meta.py` 权威输出：
  build-iso 的 `iso-path` 步骤输出 `name`/`path`，job outputs 暴露 `iso_name`/`iso_path`。
* artifact index 创建、下载核验、Release Gate `--iso`、最终 ISO 上传均使用
  `needs.build-iso.outputs.iso_path` 与其 `.sha256`，移除了 glob 拼接。
* 运行时步骤原硬编码 `--iso build/iso/lxos-0.2.0-dev-amd64.iso` 已改为
  `--iso ${{ steps.iso-path.outputs.path }}`；最终上传不再使用 `build/iso/*.iso` / `*.sha256`。
* workflow 测试新增：无硬编码版本化 ISO 名、最终上传使用权威路径、无 glob fallback。

## 验证

`pytest -q tests/build/test_ci_workflow.py` → **25 passed**；全量 `pytest -q` → **486 passed**。
YAML 解析通过，release-gate 步骤顺序中 env-protection 已位于任何 verify key 使用之前。

## 结论

ISO_PATH_CONSISTENCY：**PASS**（代码与自动化检查层面）。
FINAL_ISO_SHA256_CONSISTENCY：**NOT VERIFIED** —— 云端 workflow 仍因 PAT 无 `actions:write` 返回
HTTP 403，没有真实 Run ID/artifact，无法下载最终产物并重算 SHA256。
