# P0 未跟踪源码身份与竞态检测

## 实现

扩展 `tools/build_identity.py`（schema_version 1→2）：

* 新增 `git_status_entries()`：用 `git status --porcelain=v1 -z --untracked-files=all` 解析路径，正确处理
  重命名/复制对与特殊字符。
* 新增 `_file_fingerprint()`：记录文件 kind、mode、size、SHA256（流式，单文件上限 8 MiB）、
  符号链接目标哈希；未跟踪文件的**内容**真正进入身份，不再只有路径。
* `_source_snapshot_once()` 产出：committed tree hash、tracked binary diff hash、未跟踪文件数量与内容哈希、
  被忽略文件数量/路径披露哈希（其内容**有意排除**，否则构建产物会使构建后复验必然失败）、
  子模块状态哈希、文件模式哈希、竞态指纹（含 mtime）。
* `source_tree_snapshot()` 间隔 50 ms 采集两次；若竞态指纹不同抛 `IdentityRaceError`，拒绝冻结身份。
  干净树仍等价于 HEAD tree hash（避免把 tracked mode 混入导致干净树误判）。
* `freeze_identity()` 写入 8 个新字段并进入 `identity_sha256`；`verify_identity()` 逐项复验未跟踪文件、
  模式、子模块、构建配置，被忽略文件记 `NOT_APPLICABLE` 而非 PASS。

## 验证

`tests/unit/test_source_tree_identity.py` 10 项：干净树哈希、未跟踪内容新增/移除/模式/符号链接变化检测、
被忽略产物排除、竞态拒绝、快照稳定、trusted 冻结拒绝脏树、冻结披露字段 —— 全部通过。

真实竞态攻击样本：**NOT VERIFIED**（没有并发修改源码的真实构建事件）；防御逻辑由单元测试覆盖。
