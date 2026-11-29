# LXOS-006 发布建议

## 结论：**NO-GO（不建议发布当前 ISO）**

当前唯一的 ISO `lxos-0.2.0-dev-amd64.iso`（SHA256 `f8e9754d…1752`）由新的强绑定审计判定为
**FAIL**：9 项关键检查失败，且根本没有冻结身份文件。历史 `build-info.json` 在 ISO 构建之后被重新生成，
声明了更晚的提交与 `dirty` 状态，旧绑定却给出 PASS —— 该产物的构建身份不可信，不能作为发布候选。

工程层面的改造已完成且质量门禁全绿（164 passed，lint/format/mypy/project-check/doc-check/build/
package-check 全 PASS），但以下发布关键项仍为 NOT VERIFIED：

| 项 | 状态 | 原因 |
| --- | --- | --- |
| 真实 GitHub Actions 云构建 | NOT VERIFIED | 无 Actions 环境变量；触发需推送本轮改动，而本任务禁止 push。 |
| trusted 冻结身份 | 未产生 | 工作树有本轮未提交改动；trusted 模式故意拒绝脏树。 |
| 中文 IME 候选窗/选字/落盘 | NOT VERIFIED | 宿主机缺 tesseract + chi_sim；读回含终端控制序列，不能证明真实输入。 |
| 可复现性 | NOT VERIFIED | 没有第二次独立构建，`SOURCE_DATE_EPOCH` 未固定。 |
| 历史产物强绑定 | FAIL | 缺身份、清单 schema/结构不合规、validation 大小不符、qemu/runtime 报告缺失。 |

## 转为 GO 的最低条件

1. 由维护者审阅并将本轮改动提交到干净工作树（不得由本任务自动提交/推送）。
2. 手动 `workflow_dispatch` 触发 `.github/workflows/iso-build.yml`，确认真实 `GITHUB_RUN_ID`、
   `GITHUB_RUN_ATTEMPT`、`github.sha`，并下载云端产物：
   `build-identity.json`（`build_type=trusted`、`source_dirty=false`）、`ci-metadata.json`、
   `artifact-binding.json`（`overall=PASS` 且无 FAIL/NOT VERIFIED 必需项）、`ci-stage-state-report.json`（PASS）。
3. 以同一干净提交、显式固定的 `SOURCE_DATE_EPOCH` 再做一次独立构建，运行 `repro-check` 得到真实的
   `BYTE_REPRODUCIBLE` 或 `FUNCTIONALLY_REPRODUCIBLE` 结论。
4. 为宿主机安装中文 OCR（tesseract + chi_sim 或等价能力），重跑中文 E2E，令候选窗/选字/落盘证据
   成为 PASS；若决定豁免，必须在发布记录中显式写明该证据为 NOT VERIFIED 的接受理由。
5. 对**新 ISO**（不是历史 ISO）运行完整绑定与运行时探测，确认所有 REQUIRED 检查为 PASS。

## 已验证、可作为工程信心的部分

* QEMU/UEFI 真实启动、登录、桌面、中文显示环境、fcitx 环境、DHCP/路由/DNS/HTTP/HTTPS 与断网恢复
  已有真实运行证据（见 05、06 号报告）；网络恢复检查已能区分断网前成功与断网后恢复。
* 所有新检查均有单元测试与反例测试；伪 PASS 路径已移除。
* 本轮没有自动推送、打标签或发布，也没有伪造任何不可验证的结果。
