# TASK-03 Release Gate 跨证据身份一致性

## 修改

重写 `tools/release_gate.py`：

* 读取 identity、binding、CI summary、state report、APT、runtime、中文 E2E、repro，以及
  build-info、manifest、CI metadata、execution evidence（存在时）。
* 以冻结身份为优先锚点，为 10 类身份字段建立索引：commit、Build ID、Source Tree Hash、
  Build Config Hash、ISO SHA256、Package Manifest SHA256、Identity SHA256、CI Run ID、
  CI Run Attempt、Workflow Identity。
* 任一证据文档声明的身份字段与锚点冲突 → `RELEASE_BLOCKED`；关键字段缺失 →
  `RELEASE_NOT_VERIFIED`（不会升级成 PASS）。旧 schema 身份不会被提升为 READY。
* 对每份带 `report_sha256` / `evidence_hash` 的证据做规范化重算；哈希不相符 →
  `RELEASE_BLOCKED`，缺失 → `RELEASE_NOT_VERIFIED`。
* TASK-04 的状态映射统一为：PASS → PASS；FAIL/TIMEOUT/BLOCKED/INVALID_EVIDENCE/
  NOT_REPRODUCIBLE → `RELEASE_BLOCKED`；NOT VERIFIED → `RELEASE_NOT_VERIFIED`。
* 报告 schema 版本升为 2，输出 `identity_anchor`、`blocked_checks`、`unverified_checks` 与
  可复现的 `report_sha256`。

## 验证

`tests/unit/test_release_gate.py` 扩展到 25 个用例，覆盖：全 PASS、binding FAIL、
repro 缺失/同主机/不可复现、中文 NOT VERIFIED、runtime/chinese 的四种决定性失败、
commit/Build ID/ISO 哈希/CI attempt/workflow 不一致、关键字段缺失、证据哈希篡改、
旧身份不升级、脏工作树、CLI。定向测试 **25 passed**。

结论：RELEASE_GATE_INTEGRITY **PASS**（代码与测试层面；真实证据链仍 NOT VERIFIED）。
