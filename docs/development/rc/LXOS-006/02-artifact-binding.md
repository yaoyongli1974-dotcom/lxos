# P0-2 强 Artifact Binding

## 实现

`tools/artifact_binding.py` 重写为 fail-closed 的 40+ 项检查（实际检查数量随输入分支变化），每项输出
`check_id / check_name / status / expected / actual / evidence / error`。状态集合包含
`PASS / FAIL / NOT_VERIFIED / NOT_APPLICABLE`；`NOT_APPLICABLE` 不进入必需集合，其他非 PASS 项
一律阻止 `overall = PASS`。

新增绑定维度：

* ISO：存在性、sidecar/validation/qemu/runtime 中的 SHA256 与实测哈希一致、文件大小一致。
* 构建信息：14 个必填字段类型/格式校验；版本、架构、Debian 基线、ISO 文件名、完整提交 SHA、
  `git_commit == commit_sha == source_commit`、`commit_dirty == source_dirty`、build id、
  `source_date_epoch`、构建配置哈希、树哈希、身份哈希。
* 清单：schema、包数量与 `len(packages)` 一致（而非采信声明值）、清单 SHA256 重算与 build-info 一致、
  提交/build id/身份字段一致。
* 报告：validation 整体状态与 ISO 大小/哈希/提交/build id；qemu/runtime 状态与 ISO 哈希/版本。
* CI：云端构建必须提供 `ci-metadata.json` 且 run id/attempt/workflow/提交一致；本地构建把 CI 检查记为
  `NOT_APPLICABLE`，缺失云端元数据则记 `NOT_VERIFIED`。
* 身份：默认读取 ISO 同目录的 `build-identity.json`，缺失即 `build_identity_present = FAIL`；
  调用 `verify_identity()` 全部检查；`trusted` 构建若工作树脏则失败。

报告 `schema_version = 2`，含 `checks`、`failed_checks`、`unverified_checks`、`required_checks`、
`overall`、`status_model`、`report_sha256`。CLI 新增 `--identity`、`--ci-metadata`。

## 验证

* `tests/build/test_artifact_binding.py` 重写：8 个测试覆盖匹配 PASS、错误提交、篡改验证哈希、
  缺失 qemu、篡改清单数量、脏身份、缺失身份、结构化审计字段 —— 全部通过。
* 对**历史产物**重跑（结果写入 `/tmp`，未覆盖历史 `artifact-binding.json`）：
  `overall = FAIL`，9 项失败：`build_identity_present`、`build_info_required_fields`、
  `build_info_commit`、`build_info_git_commit`、`manifest_schema`、`manifest_structure_valid`、
  `validation_iso_size`、`qemu_report_readable`、`runtime_report_readable`。
  与旧报告 `overall = PASS` 直接矛盾，证明旧绑定的弱点是真问题、新绑定能发现它。

## 限制

历史 ISO 没有冻结身份、没有云端 CI 元数据，无法被强绑定判定为 PASS；该项对历史产物是
**FAIL（身份 NOT VERIFIED）**，不应被解释为“新逻辑破坏了旧产物”，而是旧产物本来就不可信。
