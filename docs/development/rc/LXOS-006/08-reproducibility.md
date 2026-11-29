# P1-5 可复现性验证修正

## 实现（`tools/reproducibility_check.py`）

旧的 `compare_builds()` 只比对少量字段，且在输入缺字段时也可能给出 PASS。新版在任何结论之前先做
fail-closed 输入验证：

* 14 个必填 build-info 字段：version、commit_sha、architecture、debian_base、iso_filename、
  live_build_version、source_commit、build_id、build_config_hash、source_date_epoch、source_dirty、
  iso_sha256、manifest_sha256、manifest_package_count。
* 完整提交 SHA、commit 与 source_commit 一致、源树干净、`SOURCE_DATE_EPOCH` 为整数且 >= 0、
  配置哈希为 64 位十六进制、ISO 与清单 SHA256 重算一致、清单条目数与声明一致、构建环境为对象。
* 新增 `build_environment` 比对、`manifest_path_a/b`（重算清单哈希）与 `key_files_a/b`（密钥文件哈希）；
  未提供密钥文件时该项为 NOT VERIFIED，不冒充 PASS。
* 结论规则：必须为 clean source + 相同身份/环境/包集合；字节相同 → `BYTE_REPRODUCIBLE`；否则功能一致 →
  `FUNCTIONALLY_REPRODUCIBLE`；包集合/启动结构不同 → `NOT_REPRODUCIBLE`；任何输入无效 → `NOT_VERIFIED`。
* CLI 新增 `--key-files-a/--key-files-b`。

## 验证

* `tests/unit/test_reproducibility_check.py` 重写 fixture（补齐全部身份字段与唯一 build id），8 项测试
  覆盖：字节可复现、包不同 NOT_REPRODUCIBLE、缺构建 NOT_VERIFIED、CLI、缺字段、脏源、环境不一致、
  密钥文件 —— 全部通过。
* 真实两次独立构建：**NOT VERIFIED**。当前只有一个历史 ISO，没有第二次云端/本地独立构建；
  `SOURCE_DATE_EPOCH` 也未固定。新逻辑已具备判定能力，但没有被真实数据喂给过，因此不宣称可复现性已验证。
* 后续条件：在云端以同一干净提交、显式 `SOURCE_DATE_EPOCH` 做两次独立 run，上传两个 ISO/清单/身份，
  再运行 `repro-check` 才能给出真实结论。
