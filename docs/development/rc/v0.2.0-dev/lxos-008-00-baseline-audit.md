# LXOS-008 基线审计（P0）

日期：2026-11-30。任务基线分支：`fix/lxos-007-reproducibility-release-gate`。
目标分支：`fix/lxos-008-trust-boundary-recovery`（从基线创建，未直接修改 main）。

## 真实审计输出

* 实际 HEAD：`42a21569795a1c0becf401d8dcb086d5c3700b00`（LXOS-007 提交）。
  任务书写的 `fcbea5d...` 是 LXOS-007 的基线，不是本轮 HEAD；以真实 HEAD 为准。
* 分支：`fix/lxos-007-reproducibility-release-gate`，工作树干净，`origin` 跟踪一致。
* `./.venv/bin/python -m pytest -q` → **221 passed**。
* `ruff check` 与 `mypy`（21 source files）均通过。
* 无 `GITHUB_ACTIONS` / `GITHUB_RUN_ID` 等 Actions 变量；`gh` 可用，`shellcheck` 缺失。
* 本轮所有改动留在工作树；未提交、未推送、未打标签、未合并。

## 审计发现（按专项）

1. TASK-01：`build_identity.py` 只把未跟踪文件的路径写入 `git status` 摘要，未覆盖内容；
   大文件读取有 8 MiB 上限；符号链接、特殊文件、被忽略但位于构建输入路径下的文件没有完整身份认证。
2. TASK-02：执行证据的 nonce/执行 ID 存在，但独立构建判定未做双向身份校验、真实文件哈希交叉验证、
   nonce 防重放与平台信任根认证；复制 ISO 可能绕过边界。
3. TASK-03：Release Gate 只看各报告 `overall`，不比较跨文档的 commit、Build ID、ISO/manifest 哈希、
   CI run/attempt、工作流身份与证据哈希；缺失字段不会阻断 PASS。
4. TASK-04：中文与运行时验证把大量失败折叠为 `NOT VERIFIED`，缺少显式的
   FAIL/TIMEOUT/BLOCKED/INVALID_EVIDENCE 分类与身份绑定。
5. TASK-05：`ci_stage_status.py` 虽有 fsync/os.replace，但缺少多进程锁、过期写入检测、
   崩溃恢复持久化与证据一致性复核。

以上缺陷均在本轮按专项修复，详见 01–08 号报告；结论见 09 号报告。
