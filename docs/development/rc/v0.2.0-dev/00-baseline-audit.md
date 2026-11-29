# LXOS-007 基线审计（P0）

日期：2026-11-30。基线提交：`fcbea5d5509c526cad9dad69a610e2e3e5fdef48`（LXOS-006 已推送）。
目标分支：`fix/lxos-007-reproducibility-release-gate`（从基线创建，HEAD 未改动）。

## 环境事实（改造前，真实输出）

* 分支 `main`，工作树干净，`origin/main` 与本地 HEAD 一致。
* `./.venv/bin/python -m pytest -q` → **164 passed**。
* 无 `GITHUB_ACTIONS` / `GITHUB_RUN_ID` 等 Actions 变量；`gh` 可用；`shellcheck` 缺失。
* 变更留存：本轮所有改动留在工作树，未提交、未推送、未打标签。

## 发现的具体缺陷

1. `tools/reproducibility_check.py::compare_builds()` 的 `mandatory` 集合不含 `key_files_match` 与
   `iso_boot_structure`；即使两者为 FAIL/NOT VERIFIED，只要包集合一致仍会返回 `FUNCTIONALLY_REPRODUCIBLE`。
   `byte_identity` 采信声明哈希；`two_independent_builds` 只比较路径字符串。
2. `_manifest_hash()` 在缺少清单文件时回退到 build-info 中声明的哈希，形成自证循环。
3. `package_set()` 静默跳过非对象/缺字段的条目。
4. `_validate_build()` 只检查环境是“非空 dict”，无字段、类型和来源校验。
5. `tools/build_identity.py::source_tree_hash()` 只用 `git status` 路径表达未跟踪文件，不含其内容；
   无竞态检测；未建模文件模式、符号链接、子模块与被忽略文件。
6. `tools/ci_stage_status.py::_atomic_write_json()` 有 fsync/replace 但无并发锁、版本与中断恢复。
7. 缺少构建执行证据模块（随机数/nonce、宿主/运行器信任边界）与统一 Release Gate 模块/工作流作业。

以上缺陷均已在本轮按 P0/P1 优先级修复，详见 01–07 号报告。
