# P0-1 源码 / 构建身份冻结

## 实现

新增 `tools/build_identity.py`，在构建**之前**冻结不可事后改写的身份：

| 字段 | 来源 |
| --- | --- |
| `source_commit` | `git rev-parse HEAD`（完整 SHA，拒绝短 SHA / `unknown`） |
| `source_dirty` | `git status --porcelain=v1 --untracked-files=all` |
| `source_tree_hash` | 干净树 = `HEAD^{tree}`；脏树 = `sha256(tree + sha256(binary diff) + sha256(status))`，不写 git |
| `build_config_hash` | VERSION、Makefile、pyproject.toml、`config/live-build/**`、`scripts/build/**` 的内容哈希 |
| `source_date_epoch` | `SOURCE_DATE_EPOCH`（未设置时记录 `0`，绝不伪称已固定） |
| `build_id` | 必填、唯一、格式受 `BUILD_ID_RE` 约束 |
| `build_type` | `trusted`（默认）或 `experimental`（必须显式请求） |
| `ci_*` | 从 Actions 环境变量读取；本地构建标记 `local`、run id 为空 |
| `identity_sha256` | 上述字段规范化 JSON 的 SHA256，用于自验 |

`freeze()` 在 `trusted` 模式下拒绝脏工作树（抛 `DirtyWorkspaceError`，列出脏文件）；只有
`--experimental --allow-dirty` 才可继续。`verify()` 重新计算提交、工作树、树哈希、配置哈希并逐项比对
（`identity_commit_unchanged`、`identity_worktree_clean`、`identity_source_tree_hash`、
`identity_build_config_hash` 等），任何一个 FAIL 都使验证失败；`NOT_VERIFIED` 不被当作 PASS。

CLI：`build_identity.py freeze ...` / `verify ...`，原子写入（临时文件 + `os.replace`）。

## 构建链集成

* `scripts/build/lxos-build-iso` 新增 `--build-id`、`--experimental`；未给定时生成唯一 ID；在任何
  `check-build-env` / `lb config` / `lb build` 之前调用 `freeze`，输出 `build/iso/build-identity.json`。
* ISO 选取由“mtime 最大”改为 `-newer .build-start-marker`，避免复用旧 ISO。
* 构建结束后调用 `verify --expected-commit <冻结提交>`；脚本 `set -euo pipefail`，身份变化即失败。
* `scripts/build/lxos-generate-build-info` 与 `lxos-generate-manifest` 均接受 `--identity`，
  提交号、脏状态、build id、时间戳全部来自冻结文档，不再读取实时状态。
* `tools/build_info.py` / `tools/package_manifest.py` 支持 `identity=` 参数；传入时冻结身份覆盖调用方
  的实时值，若提交号冲突直接报错。单元测试 `test_strong_build_info.py` 保持通过。

## 状态

* 单元测试与构建脚本测试通过（全量 163+，见 09 号报告）。
* 历史 ISO 的冻结身份文件不存在 → **NOT VERIFIED**（无法追溯构建时源码）。
* 当前工作树包含本轮改动（未提交），因此不能以 `trusted` 模式冻结当前树；这是有意的防作弊行为。
  真正的 trusted 身份只能在干净提交的云端构建中产生。
