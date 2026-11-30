# TASK-01 构建输入完整身份认证

## 修改

* `tools/build_identity.py`：schema 版本 2 → 3；新增
  `INPUT_MANIFEST_SCHEMA_VERSION=1`、`BUILD_INPUT_PREFIXES` 与带理由的 `EXCLUSION_RULES`。
* `_secure_file_hash()` 使用 `O_NOFOLLOW`、完整流式 SHA256（取消 8 MiB 上限）与
  lstat/fstat/lstat 竞态指纹；`_symlink_target_hash()` 拒绝绝对路径和逃出仓库的符号链接。
* `input_manifest()` 将文件分类为 `build_input` / `non_build_input` / `excluded`；
  构建输入路径下的特殊文件（FIFO 等）直接 `IdentityError`；被忽略的构建输出只披露路径/大小，
  不进入摘要；排除规则本身进入摘要，排除事件发生次数不进入摘要，避免构建产物使身份失效。
* `_source_snapshot_once()` 把输入清单哈希纳入竞态指纹；`freeze_identity()` 写入
  `input_manifest_schema/sha256/build_files/non_build_files/excluded_files/ignored_build_files`。
  身份哈希失败对 trusted 和 experimental 一律 fail-closed。
* `verify_identity()` 对旧 v2 身份明确判定 schema FAIL，并增加输入清单哈希与计数比较。
* `tools/build_environment.py` 通过 `--identity` 把 `build_id/source_commit/identity_sha256/
  input_manifest_sha256` 绑定到环境报告；缺失或冲突不再升级为 PASS。
* `scripts/build/lxos-build-iso` 记录冻结输入清单哈希到构建日志。

## 验证

`tests/unit/test_source_tree_identity.py` 扩展到 18 个用例，覆盖：同大小被忽略文件变更、
大于 8 MiB 文件变更、符号链接逃逸、FIFO 特殊文件、排除理由可审计、冻结后输入变更、
旧身份不可信、哈希失败 fail-closed。TASK-01 相关定向测试 **40 passed**；
ruff check、ruff format --check、mypy 均通过。

结论：SOURCE_INPUT_TRUST **PASS**（代码实现与自动化测试层面；真实构建仍 NOT VERIFIED）。
