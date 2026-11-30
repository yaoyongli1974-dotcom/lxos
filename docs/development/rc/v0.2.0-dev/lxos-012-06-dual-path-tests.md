# LXOS-012 Release Gate 双路径真实探针测试

## 根因与修复

旧探针把证据复制到普通临时目录（无 `.git`），而 Release Gate 在该目录执行
`git status --porcelain` 得到 `dirty=unknown`，因此 Path B 永远无法得到 `RELEASE_READY`；
旧桩 gate 掩盖了这一点。另一缺陷是 ISO 路径推导为 `<root>/iso/...`，实际证据位于 `<root>/build/iso/...`。

修复（仅涉及允许的四个文件）：

* `tools/release_gate.py` 新增 `verification_root` / `worktree_expectation='isolated'` /
  `verification_evidence_prefix='build/'`。isolated 模式要求真实 git worktree：
  `.git` 存在、`rev-parse --is-inside-work-tree`、`show-toplevel` 等于给定 root、HEAD 可解析且与
  `expected_commit` 或证据锚点一致；只排除折叠的未跟踪 `?? build/` 证据副本，其余变更一律阻断。
  缺失/非法 git 信息 → NOT VERIFIED；脏工作树/HEAD 不符 → RELEASE_BLOCKED；无布尔绕过。
  默认 `auto` 行为不变。报告新增 `worktree_expectation`、`verification_root`、
  `verification_head`、`verification_evidence_prefix`。CLI 新增
  `--verification-root` 与 `--worktree-expectation {auto,isolated}`。
  移除隐式 ISO 文件名回退：`--iso` 必须显式给出。
* `tools/release_gate_path_probe.py` 通过 `git worktree add --detach` 从证据 `source_commit`
  创建两个真实独立 worktree（缺少本地 commit 直接 fail closed），`finally` 清理 prune。
  路径 A 破坏 `reproducibility.json` 并重算规范哈希；路径 B 使用原始证据。
  两者都调用真实 `tools/release_gate.py`，捕获脱敏 argv、真实退出码、输出摘要（SHA256 + 行数 + 脱敏预览）、
  gate 报告路径/哈希、身份锚点、commit/workflow、ISO SHA，并在采信结论前核验报告真实性。
  不内置 `expected_*` 结论键。schema 升至 2；新增 `--source-repo`、`--gate-script`（仅测试）。

## 测试结果

* 定向：`pytest -q tests/unit/test_release_gate_path_probe.py tests/unit/test_release_gate.py`
  → **64 passed in 4.19s**
* 全量：`pytest -q` → **467 passed in 28.68s**
* ruff check / ruff format --check / mypy（25 source files）：全部通过

覆盖：Path A 真实 RELEASE_BLOCKED 且非零退出；Path B 在真实隔离 worktree 中达到 RELEASE_READY 且零退出；
无/错误 attestation key 不会强制 READY；脏 worktree 阻断；缺失 git 信息 NOT VERIFIED；
缺失 source commit NOT VERIFIED；伪造 gate 报告被拒绝；无硬编码结论；CLI `--iso` 必需校验。

注意：这是本地真实代码执行证据，不是云端 workflow 运行证据。云端双路径验收仍 NOT VERIFIED。

