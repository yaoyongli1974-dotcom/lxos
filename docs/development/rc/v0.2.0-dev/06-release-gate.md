# P0 统一 Release Gate

## 实现

新增 `tools/release_gate.py`，把分散证据汇总为一个不可伪造的发布结论：

* 结论枚举：`RELEASE_READY` / `RELEASE_BLOCKED` / `RELEASE_NOT_VERIFIED`。
* `evaluate_gate(root, paths=...)` 读取身份、强绑定、CI 汇总、生命周期状态报告、APT 审计、运行时报告、
  中文 E2E、可复现性报告；缺失或不可读文件按空处理（绝不默认 PASS）。
* 判定：身份必须 trusted 且 clean；binding 必须 PASS 且 failed/unverified 列表为空；CI 汇总必须 PASS 且带
  真实 `GITHUB_RUN_ID`；状态报告 PASS；APT/runtime PASS；中文 E2E 非 PASS 记 NOT_VERIFIED；
  可复现性必须为 BYTE/FUNCTIONALLY_REPRODUCIBLE（`NOT_REPRODUCIBLE` → FAIL，缺失 → NOT VERIFIED）；
  独立性必须为 `INDEPENDENCE_VERIFIED`（`INDEPENDENCE_FAILED` → FAIL，`SAME_HOST`/缺失 → NOT VERIFIED）；
  工作树脏 → FAIL。任一 FAIL → BLOCKED；否则任一 NOT_VERIFIED → NOT_VERIFIED；全 PASS 才 READY。
* 报告含 `checks`、`blocked_checks`、`unverified_checks`、`report_sha256`；CLI 仅 READY 返回 0。

## 验证

`tests/unit/test_release_gate.py` 9 项：全 PASS → READY、绑定 FAIL → BLOCKED、缺可复现性 → NOT VERIFIED、
SAME_HOST → NOT VERIFIED、NOT_REPRODUCIBLE → BLOCKED、中文 NOT VERIFIED → NOT VERIFIED、脏树 → BLOCKED、
报告哈希与 CLI、缺身份 → NOT VERIFIED —— 全部通过。测试夹具刻意把 git 仓库与证据目录放在不同路径，
避免测试产物把工作树弄脏而误判 BLOCKED。

当前真实证据下运行该 gate 只能是 **NOT VERIFIED / BLOCKED**（无云端 run、无独立构建），不会发出 READY。
