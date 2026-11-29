# P1-2 中文 IME 端到端验证

## 修复的伪 PASS

旧 `chinese_e2e_probe.py` 用 guest shell `echo` 创建 `/tmp/lxos-cjk.txt`，再把读回的 UTF-8 片段当作
“中文已输入并提交”的 PASS —— 与输入法无关。本轮彻底移除该伪造路径。

## 新证据模型

`tools/chinese_e2e_probe.py` 定义 13 项证据：

`live_boot, live_login, display_available, input_focus_verified, ime_environment, editor_launched,
pinyin_typed, candidate_window, candidate_selected, text_committed, save_reopen_compare,
no_shell_file_forgery, ocr_available`

`assess_evidence(observations)` 是纯函数，规则严格：

* `pinyin_typed` 只有“按键已发送 + 焦点已确认 + IME 环境存在 + 文件读回含 UTF-8 中文 + 无 shell 伪造”才 PASS。
* `candidate_window` / `candidate_selected` 必须由 VNC 截屏 + tesseract(chi_sim) OCR 看到中文候选/提交结果；
  OCR 不可用即 NOT VERIFIED。
* 发现 shell 造文件直接记 `no_shell_file_forgery = FAIL`，整体失败。
* 报告 `schema_version = 2`，缺失证据一律 NOT VERIFIED，绝不默认 PASS。

运行时流程：QEMU/UEFI 启动 → 串口登录 → 查询 `$DISPLAY`、活动窗口（xdotool/xprop）、IME 环境变量 →
启动 mousepad → QEMU monitor `sendkey` 注入拼音 → 截屏 OCR → `spc/ret/ctrl-s` → 串口读回文件 →
重开对比。`tests/unit/test_chinese_e2e_evidence.py` 7 项测试覆盖真实判定与反例，全部通过。

## 实际运行结果（真实 QEMU）

命令：`tools/chinese_e2e_probe.py --iso build/iso/lxos-0.2.0-dev-amd64.iso --timeout 120`。

报告：`build/iso/chinese-e2e/chinese-e2e.json`，`overall = NOT_VERIFIED`（退出码 1）。

| 证据 | 结果 |
| --- | --- |
| live_boot / live_login / display_available / input_focus_verified / ime_environment / editor_launched | PASS |
| pinyin_typed / candidate_window / candidate_selected / text_committed / save_reopen_compare | NOT VERIFIED |
| no_shell_file_forgery | PASS |
| ocr_available | NOT VERIFIED |

原因：宿主机无 `tesseract` 与 `chi_sim` 训练数据，读回内容还包含终端控制序列，无法可靠证明候选窗/
选字/中文落盘。按“不可验证必须 NOT VERIFIED”原则，本项**不宣称 PASS**。
