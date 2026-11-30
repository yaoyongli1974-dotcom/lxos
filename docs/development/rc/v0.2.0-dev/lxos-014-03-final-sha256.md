# LXOS-014 最终 Artifact SHA256 验证（代码级）

## 实现

`.github/workflows/iso-build.yml` 新增 `Download final artifact and verify SHA256` 步骤，位于最终 ISO 上传之后：

* 通过 `gh run download ... --name ${{ needs.build-iso.outputs.final_artifact }} --dir final-artifact` 下载真实最终 artifact。
* 对下载后的权威 ISO 重新计算 SHA256。
* 与源 ISO、`*.sha256` sidecar、`build/release/artifact-index.json` 中的身份与哈希逐项比对。
* 校验失败时写入 `build/release/final-artifact-sha256.json` 并以非零退出码失败；成功时上传该报告。
* 仍使用 `needs.build-iso.outputs.iso_path` 权威路径，无 glob、无拼接、无默认文件。

工作测试覆盖：最终 SHA256 步骤存在、位置在最终上传之后、使用权威 artifact 名称、失败非零。workflow 测试 33 passed。

## 真实验证状态

截至本报告：尚无修复后真实云端 run（旧 run `46375671055` 使用修复前 commit `b09d88f`，已失败；最新修复提交 `c09b876` 尚未完成云端验收）。因此：

FINAL_ISO_SHA256_CONSISTENCY：**NOT VERIFIED**。本地代码与测试通过不能替代真实 artifact 下载与 SHA256 一致性验证。
