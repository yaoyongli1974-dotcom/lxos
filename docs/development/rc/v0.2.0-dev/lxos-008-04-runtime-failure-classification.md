# TASK-04 中文输入及运行验证失败分类

## 修改

* `tools/boot_status.py`：新增 `INVALID_EVIDENCE` 合法状态；`evaluate()` 的判定顺序为
  FAIL → INVALID_EVIDENCE → TIMEOUT → BLOCKED；`exit_code(INVALID_EVIDENCE)=2`。
* `tools/chinese_e2e_probe.py`：`assess_evidence()` 用显式阶段标志分类：
  `*_failed` → FAIL，超时 → TIMEOUT，`*_blocked` → BLOCKED，
  `evidence_identity_mismatch` → INVALID_EVIDENCE；重新打开内容不一致改为真实 FAIL。
  `--identity` 把 ISO SHA256、Build ID、Source Commit、Source Tree Hash、Identity SHA256
  写入报告；报告 schema 升为 3，含规范化 `report_sha256`。
* `tools/qemu_runtime_probe.py`：新增 `error_status()`、`BLOCKED/TIMEOUT/INVALID_EVIDENCE`
  与统一 `evaluate()`；`write_report()` 写入身份字段与报告哈希；异常时写诚实失败报告而不是裸退出。

## 验证

`tests/unit/test_chinese_e2e_evidence.py` 扩展显式 FAIL/TIMEOUT/BLOCKED/INVALID_EVIDENCE 用例；
新增 `tests/unit/test_runtime_failure_classification.py`（5 用例）。连同网络韧性用例，
定向测试 **34 passed**。

## 真实运行环境说明

本地缺少 tesseract 中文 OCR；此前真实中文探针报告为 NOT VERIFIED，不能冒充 PASS。
运行探针的真实网络恢复证据已通过 RE* 标记验证，但本轮没有重新执行完整 ISO 构建。

结论：CHINESE_INPUT_VALIDATION **NOT VERIFIED**（真实 IME 完成证据未取得）。
