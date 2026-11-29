# P1 构建环境类型化 Schema

## 实现

新增 `tools/build_environment.py`（独立于 `reproducibility_check.py`，避免循环导入）：

* `REQUIRED_FIELDS` 12 项、`OPTIONAL_FIELDS` 4 项、`VOLATILE_FIELDS` 5 项，配套 `FIELD_TYPES`。
* `capture_environment()` 真实读取 `/etc/os-release`、`platform.machine()`、`SOURCE_DATE_EPOCH`、
  `/etc/apt/sources.list{,.d/*}` 的 SHA256、`/etc/timezone`、`dpkg-query live-build` 版本、
  `git/lb/xorriso/qemu/dpkg-query --version`；目标架构与 Debian 基线来自 `lxos_meta` 声明。
  无法观测的组件记 `NOT_VERIFIED`，并为每个字段记录 provenance（observed/declared/unavailable）。
* `validate_environment()` fail-closed：字段存在、类型、epoch >= 0、apt 哈希格式、工具字典、
  provenance 完整性；缺失的可选组件记 `NOT_APPLICABLE`。
* `compare_environments()` 明确忽略 volatile 字段（runner/job/run id/时间），只比较稳定必填字段。
* CLI：`capture` / `verify`，默认输出 `build/release/build-environment.json`。

## 验证

`tests/unit/test_build_environment.py` 8 项：合法文档 PASS、缺字段 FAIL、错误类型 FAIL、负 epoch FAIL、
可选缺失 NOT_APPLICABLE、capture 含全部必填字段、compare 忽略 volatile、CLI verify —— 全部通过。
`debian_base` 按 `lxos_meta.DEBIAN_RELEASE = "13"`（字符串）定型。
