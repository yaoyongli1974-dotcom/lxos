# TASK-02 独立构建真实性边界

## 修改

由独立子任务完成，仅改动 4 个允许文件：

* `tools/build_execution_evidence.py`：新增 `execution_identity()`，输出带 `identity_status`
  与 `attestation_status` 的规范化身份；新增真实 HMAC-SHA256 平台认证
  (`sign_platform_attestation` / `verify_platform_attestation` / `attestation_status` /
  `load_attestation_key`)。没有可信信任根密钥时，`INDEPENDENCE_VERIFIED` 不可达。
* `compare_evidence()` / `_independence()` 重写为双向校验：nonce、执行 ID、Build ID、
  commit、runner/host/CI run/attempt/workflow 全部交叉检查；对日志、ISO、manifest 做真实文件哈希
  交叉验证；复制产物或路径复用会导致 `INDEPENDENCE_FAILED`。
* `tools/reproducibility_check.py`：`compare_builds()` 增加 `attestation_key`、expected commit、
  路径复用检测与 CLI `--attestation-key`；字节相同的 ISO 不再被误判为复制。
* 对应测试扩展到 `tests/unit/test_build_execution_evidence.py` 与
  `tests/unit/test_reproducibility_check.py`。

## 验证

定向测试 **57 passed**；ruff check、ruff format --check、mypy 均通过。

## 真实边界说明

本任务没有第二个独立 runner 或可信平台密钥的真实执行证据，因此自动化验证只能证明：
伪造证据 → `INDEPENDENCE_FAILED`；同主机 → `SAME_HOST`；缺少信任根 →
`INDEPENDENCE_NOT_VERIFIED`。真实独立构建信任不能由代码测试冒充。

结论：INDEPENDENT_BUILD_TRUST **NOT VERIFIED**（真实独立构建未执行）。
