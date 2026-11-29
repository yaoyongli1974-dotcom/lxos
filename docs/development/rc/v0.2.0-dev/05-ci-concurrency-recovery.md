# P0 CI 并发、中断恢复与失败注入

## 实现

扩展 `tools/ci_stage_status.py`：

* `state_lock(path)` 使用 `fcntl.flock` 对同级 `.lock` 文件加排他锁；
  `create_state()` / `transition_state()` 加锁后委托给 unlocked 实现，跨进程并发写同一 attempt 不再竞争。
* `recover_state_directory()` 清理中断写入遗留的 `.*.<pid>.<uuid>.tmp`；损坏的状态文件改名为
  `.corrupt-<ts>` 隔离（不静默修复）；未终态阶段仍记完整性问题，overall 只有无问题/无隔离才 PASS。
* `inject_failure()` 支持 `fail` / `timeout` / `block` / `interrupted-write`，仅写非 PASS 结果，
  并落盘 `injection-<stage>-<ts>.json` 审计记录；interrupted-write 会留下 RUNNING 状态与孤儿临时文件，
  正好用于验证恢复路径。
* CLI 新增 `recover --dir`、`inject-failure --dir --stage --kind --reason`。

## 验证

`tests/unit/test_ci_concurrency_recovery.py` 9 项：并发创建单赢家、并发跃迁单赢家、清理孤儿临时文件、
隔离损坏状态、未终态保持 FAIL、三种注入永不 PASS、中断写注入、CLI recover/inject —— 全部通过。
注：`final_status()` 有意把 TIMEOUT 归并为 FAIL；recover 对合法的终态 FAIL 返回 overall PASS（状态仍是
FAIL，不会被洗白）。

真实 SIGKILL/并发 CI 事件：**NOT VERIFIED**（无真实 Actions 运行）。
