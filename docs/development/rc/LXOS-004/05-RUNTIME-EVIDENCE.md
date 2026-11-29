# 05 — LXOS-004 桌面 / 中文 / 网络运行证据

## 状态

本地真实 QEMU 运行证据：**PASS**；交互式中文逐字输入与浏览器网页访问：**NOT VERIFIED**。

## 工具

新增 `tools/qemu_runtime_probe.py`：

- 用 OVMF pflash（code + 复制的 VARS）与 KVM 启动 canonical ISO；
- QEMU `-display vnc=:59` 渲染真实图形桌面，Unix 串口 socket 用于登录与命令执行，QEMU monitor socket 用于 `screendump`；
- 以文档化的 Live 用户 `lxos` / `live` 登录，执行只读命令：`id`、`loginctl`、`systemctl`、`locale`、`fc-match`、环境变量、`ps`、`ip`、`getent`；
- 解析串口与截图，输出 `runtime-evidence.json`，五项必需检查：`xfce_desktop`、`chinese_display`、`chinese_input_environment`、`network_connectivity`、`runtime_services`。

## 真实结果

`./tools/qemu_runtime_probe.py --iso build/iso/lxos-0.2.0-dev-amd64.iso --output-dir build/iso/runtime-evidence --timeout 120` → exit 0，Overall PASS，五项全 PASS。

证据：

- `runtime-desktop.ppm`：1280×800 PPM，43 种有效颜色；
- `ps`：存在 `xfce4-session`、`xfwm4`；`loginctl` 有 seat0 tty1 图形会话；
- `LANG=zh_CN.UTF-8`、`locale -a` 含 `zh_CN.utf8`；`fc-match "Noto Sans CJK SC"` → `NotoSansCJK-Regular.ttc`；
- `GTK_IM_MODULE=fcitx`、`QT_IM_MODULE=fcitx`、`XMODIFIERS=@im=fcitx`；
- `ens3` DHCP `10.0.2.15/24`，默认路由 `10.0.2.2`，DNS `198.18.0.170`；
- `NM=active`、`LM=active`（NetworkManager 与 LightDM）。

## 历史修复

第一轮探测因 ANSI 转义、两行式 `systemctl is-active` 输出、`-display none` 导致空截图而 NOT_VERIFIED；第二轮因稀疏采样只看到黑色；最终改为去 ANSI、拆分服务探测、VNC 渲染、逐像素采样后 PASS。日志：`build/test/reports/lxos004-runtime-probe.log`。

## 仍未验证

未做按键注入→候选词→中文上屏的交互式录屏；未启动浏览器访问网页。环境变量与字体只能证明中文环境具备，不能证明用户输入法交互完整可用。
