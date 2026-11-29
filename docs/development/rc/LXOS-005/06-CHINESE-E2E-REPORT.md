# LXOS-005 中文桌面端到端验证报告

## 1. 结论

| 项目 | 状态 |
|---|---|
| 中文显示（LANG + locale + CJK 字体 + 可视桌面） | PASS |
| 中文输入环境（GTK/QT/XMODIFIERS fcitx） | PASS |
| 拼音键入 → 候选窗 → 选字 → 文本入库 → 保存重开 | **NOT VERIFIED** |

按任务规则，端到端中文输入链未取得真实证据时不得记为 PASS。

## 2. 已取得的真实证据

`tools/qemu_runtime_probe.py` 生成的 `build/iso/runtime-evidence/runtime-evidence.json`：

- `chinese_display = PASS`：`LANG=zh_CN.UTF-8`、`zh_CN.utf8` 已生成、`fc-match "Noto Sans CJK SC"` 命中 `NotoSansCJK-Regular.ttc`。
- `chinese_input_environment = PASS`：`GTK_IM_MODULE=fcitx`、`QT_IM_MODULE=fcitx`、`XMODIFIERS=@im=fcitx`。
- `xfce_desktop = PASS`：QEMU monitor screendump（1280×800 PPM）与 `xfce4-session` / `xfwm4` 进程证据。
- `runtime_services = PASS`：NetworkManager / lightdm active。

## 3. 端到端尝试

新增可执行 `tools/chinese_e2e_probe.py`：

- QEMU 以 OVMF pflash + KVM + VNC `:60` 启动真实 ISO；
- 串口以文档化 live 用户登录，启动 `DISPLAY=:0 xfce4-terminal`；
- 通过 QEMU monitor `sendkey z h o n g w e n` 尝试输入拼音，screendump 保留候选画面；
- `sendkey spc` 选字、`ret` / `ctrl-d` 结束并写入 `/tmp/lxos-cjk.txt`；
- 串口读取文件内容并按 `LX OS 中文输入测试`、`桌面系统与 AI 应用测试`、`边缘计算设备管理` 三个片段比对。

脚本对无法观察的阶段一律写 NOT_VERIFIED，绝不因"发出了按键"就判 PASS。

## 4. 失败原因

对 `build/iso/chinese-e2e/cjk-candidates.png` 的实际目视检查显示终端为空，按键未送达 guest 图形终端。原因可能是 VNC 焦点未落在 xfce4-terminal、QEMU `sendkey` 与 X11 焦点不匹配、或 screendump 捕获时窗口尚未聚焦。因此：

- `pinyin_typed = NOT_VERIFIED`（sendkey 已发出，但送达未证明）
- `candidate_window = NOT_VERIFIED`（候选窗需要视觉/OCR 证据）
- `candidate_selected = NOT_VERIFIED`
- `text_committed = NOT_VERIFIED`（文件中无目标中文片段）
- `save_reopen_compare = NOT_VERIFIED`

报告文件 `build/iso/chinese-e2e/chinese-e2e.json` 与截图保留，可供复核。

## 5. 升级到 PASS 的条件

1. 使用可观察的图形输入通道（如 guest 内 `xdotool type` 配合已证明聚焦的窗口，或可信 VNC 客户端注入并记录焦点）；
2. screendump/OCR 明确显示拼音候选窗口与选中动作；
3. 保存文件中逐字包含三个目标中文片段，编码为 UTF-8；
4. 重开文件比对一致。

@1011@