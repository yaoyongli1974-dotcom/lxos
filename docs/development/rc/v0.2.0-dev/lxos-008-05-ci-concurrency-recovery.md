# TASK-05 CI 多进程并发及崩溃恢复

## 修改

由独立子任务完成，仅改动 `tools/ci_stage_status.py` 与
`tests/unit/test_ci_concurrency_recovery.py`：

* 新增 `stage_lock()`（每阶段 flock）与 `_directory_lock()`（共享锁用于状态变更，
  排他锁用于恢复/注入）；保留 `state_lock()` 兼容接口。
* `create_state()` / `transition_state()` 在锁内重新检查最新 attempt，过期写入抛出
  `StageStateError`；新增可选 `expected_attempt`。
* PASS 状态记录证据文件 SHA256；`verify_state_evidence()` / `verify_evidence()` 与 CLI
  `verify-evidence` 把缺失或篡改证据降级为完整性问题，不会保留虚假 PASS。
* `recover_state_directory()` 在排他锁下清理孤立临时文件、隔离损坏 JSON，并持久化
  `ci-recovery-report.json`，使降级结论进入后续 summary；未结束的 attempt 永不晋升 PASS。
* 失败注入 `inject-failure` 仅在共享目录锁内运行，且不注入 PASS。

## 验证

新增 9 个用例，其中 5 个使用真实 `multiprocessing` fork 子进程，覆盖 6 进程同阶段竞争、
不同 attempt 并发、延迟过期写入、SIGKILL RUNNING 进程、SIGKILL 持锁进程、截断 JSON、
孤立临时文件、fsync/os.replace 失败、证据篡改与缺失、锁异常释放。
两个生命周期测试文件合计 **25 passed**；ruff、format、mypy 均通过。

## 工作流集成

`iso-build.yml` 新增 `Recover interrupted CI states and verify evidence` 步骤，
在状态汇总前执行 `recover` 与 `verify-evidence`，并上传两份报告。

结论：CI_RECOVERY_VALIDATION **PASS**（代码与自动化测试层面）。
