# LXOS-013 本地继续加固：发布密钥边界自动核验

## 背景

用户选择“本地继续加固（推荐）”：不依赖 GitHub 平台权限，只补充可在本地真实验证的安全检查，
云端与 Protected Environment 仍保持 NOT VERIFIED，不伪造 PASS。

## 修改

* `tools/environment_protection_verify.py`：
  * `_CHECK_NAMES` 增加 `release_key_boundary`。
  * 新增 `_release_key_boundary(block)` 并让 `_workflow_checks()` 返回第三个检查。
  * 判定规则：release-gate 缺失、verify key 未被任何步骤使用 → `NOT_VERIFIED`；
    缺少 `environment_protection_verify.py` 步骤、环境验证步骤晚于首个 key 使用步骤、
    或缺少 `$RUNNER_TEMP` / `umask` / `trap` / `chmod 600` 临时密钥卫生措施 → `FAIL`；
    顺序与卫生均满足 → `PASS`。
  * 现有 `_finish()` / canonical `report_sha256` / repo、environment、workflow、commit、run_id、
    run_attempt 绑定保持不变。
* `tests/unit/test_environment_protection_verify.py`：
  * 内联 WORKFLOW fixture 在首个 key 使用步骤之前加入 env-protection 步骤及密钥卫生字符串。
  * 两处精确状态字典断言加入 `release_key_boundary: PASS`。
  * 保留全部原有测试，新增：缺少 verifier 步骤 → FAIL；verifier 晚于 key 使用 → FAIL；
    缺少 umask → FAIL；无 key 使用 → NOT_VERIFIED。
  * 修正 `test_workflow_swallowing_gate_error_fails` 的 anchor/replacement，使原断言继续有效。

## 验证

* `pytest -q tests/unit/test_environment_protection_verify.py` → **44 passed**。
* 全量 `pytest -q` → **490 passed in 29.05s**。
* `ruff check` PASS；`ruff format --check` 63 files already formatted；
  `mypy` Success（25 source files）。

结论：CODE_ACCEPTANCE PASS、TEST_ACCEPTANCE PASS；Protected Environment 与云端双路径仍为 NOT VERIFIED。
