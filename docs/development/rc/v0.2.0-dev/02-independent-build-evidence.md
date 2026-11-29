# P0 独立构建证据认证

## 实现

新增 `tools/build_execution_evidence.py`：

* `new_execution_evidence()` 用 `secrets.token_hex(32)` 生成 nonce、`uuid4().hex` 生成 execution id，
  记录 runner/host/job/CI run id/attempt；签名验证固定记 `NOT_VERIFIED`（本轮无签名基础设施）。
* `finalize_execution_evidence()` 从**真实文件**重算日志/ISO/清单 SHA256 并记录大小；
  `verify_evidence()` 约 16 项检查（日志含 build id、环境哈希可重算、成功退出、nonce 唯一、
  签名未验证不得冒充 PASS 等）。
* `compare_evidence()` 与 `_independence()` 输出：
  `INDEPENDENCE_VERIFIED`（不同 CI run id/attempt 与 runner）、`SAME_HOST`（同宿主或同 runner）、
  `INDEPENDENCE_FAILED`（证据 FAIL、复制 ISO、相同 nonce 等）、`NOT_VERIFIED`（信息不足）。
  复制 ISO、相同 nonce、篡改日志都会被判为 `INDEPENDENCE_FAILED`，绝不当作独立构建。
* CLI：`init` / `finalize` / `verify`；报告不写入 token/secret 字段。

## 验证

`tests/unit/test_build_execution_evidence.py` 10 项：nonce 唯一、哈希重算、篡改日志、日志缺 build id、
双 runner 独立、同宿主标记、复制 ISO 失败、相同 nonce 拒绝、CLI verify、无密钥泄露 —— 全部通过。

真实独立构建：**NOT VERIFIED**。当前本地没有两次云端 run，不能据单元测试宣称“已独立验证”。
工作流已接入 init/finalize/verify，待真实 Actions 运行产生证据后再判定。
