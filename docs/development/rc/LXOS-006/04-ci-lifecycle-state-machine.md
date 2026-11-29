# P1-1 CI 生命周期状态机

## 实现（`tools/ci_stage_status.py`）

状态集合扩展为 `PENDING / RUNNING / PASS / FAIL / BLOCKED / TIMEOUT / SKIP / NOT_VERIFIED`。
合法迁移：

```
'' -> PENDING -> RUNNING -> {PASS, FAIL, BLOCKED, TIMEOUT, SKIP, NOT_VERIFIED}
PENDING -> {SKIP, BLOCKED, NOT_VERIFIED}
终态 -> {} （不可再改写原记录）
```

* 新增 `StageStateError`、`create_state`、`transition_state`、`stage_start`、`stage_finish`、
  `stage_retry`、`latest_state`、`state_integrity`；`RETRYABLE_STATUSES={FAIL,BLOCKED,TIMEOUT}`。
* 重试只创建**新尝试文件** `state-<stage>.attempt-NN.json`，原尝试历史永不被覆盖；`retry_of` 指向
  前一次尝试。终态必须写 `method`，`SKIP/BLOCKED` 必须写 `error_summary`。
* 每个文件记录 `transitions`（含 from/to/时间）、`started_at`、`finished_at`、`duration_seconds`、
  `evidence_files`、`ci_environment`、`build_id`、`blocked_by`。
* `_atomic_write_json` 改为唯一临时文件 + `flush` + `fsync` + `os.replace` + 目录 `fsync`，失败时清理临时文件。
* `load_stages()` 同时读取旧 `stage-*.json` 与新状态文件；同一 stage 只取最新终态，残留
  PENDING/RUNNING 记为完整性问题。`summary` 覆盖 `stage_evidence_integrity` 检查。
* CLI 新增 `start / pass / fail / skip / block / retry / state-report`，保留旧 `stage / summary`。
* 工作流已按 03 号报告接入真实迁移。

## 验证

* `tests/unit/test_ci_stage_lifecycle.py` 6 项、`tests/unit/test_ci_stage_status.py` 10 项全部通过。
* 本地烟测确认：PASS 后再次 FAIL 被拒绝；FAIL 后 `retry` 生成 attempt 02；`summary` 采用 02 的
  PASS；`state-report` 为 PASS。
* 云端真实状态文件：**NOT VERIFIED**（无 Actions 运行，见 03 号报告）。
