# P0 可复现性结论闭环

## 实现

重写 `tools/reproducibility_check.py`（schema_version=2）：

* `REQUIRED_INFO_FIELDS` 扩至 18，`ENVIRONMENT_REQUIRED` 12 项，新增 `KEY_FILE_CATEGORIES`
  （kernel/initramfs/grub/efi/live_boot/core_config/ime_config）、环境比较与密钥文件清单校验。
* `validate_manifest()` 拒绝非对象条目、空 name/version/arch、重复包、声明数量与实际 `len(packages)`
  不一致，并从**真实文件**重算 SHA256；不再回退到声明哈希。
* `validate_environment()` 做字段/类型/epoch/apt 哈希/工具版本与 provenance 校验；
  未使用的可选组件记 `NOT_APPLICABLE`。
* `validate_key_file_manifest()` 要求非空字典、相对安全路径（拒绝绝对路径、`..`、`.`、重复项）、
  小写 64 位 SHA256、七个类别齐全；`compare_key_file_manifests()` 产出
  `key_files_a_valid/b_valid/categories/sets_equal/hashes_equal/match`。
* `compare_builds()` 现在接受 `execution_a/b`、`log_a/b`，检查相同 inode、执行独立性、
  全部验证记录、环境、包集合、启动结构、密钥文件。结论规则：
  任一阻塞项 FAIL/NOT VERIFIED → `NOT_VERIFIED`；密钥文件验证非 PASS → `NOT_VERIFIED`；
  功能不等 → `NOT_REPRODUCIBLE`；字节哈希相同 → `BYTE_REPRODUCIBLE`；否则
  `FUNCTIONALLY_REPRODUCIBLE`。**key_files FAIL/NOT_VERIFIED 绝不可能升级为功能可复现。**

## 验证

`tests/unit/test_reproducibility_check.py` 重写为 18 项：字节/功能可复现、密钥哈希差异、缺失/空/
目录穿越的密钥清单、密钥集合差异、清单缺版本、数量不符、ISO 哈希不符、缺身份/环境、相同 build id、
复制 ISO 伪装、日志缺 build id、不同提交、不同环境、CLI —— 全部通过。

结论（`pytest -q` 全量 221 passed）：代码与自动化层面 PASS；真实两次独立构建不可用，因此真实
可复现性结论为 **NOT VERIFIED**。
