# P1-3 网络断网恢复强验证

## 实现（`tools/qemu_runtime_probe.py`）

旧检查只需“carrier 掉到 0 再回到 1 + IP + 任意位置的 deb.debian.org 字符串”，断网前的成功证据即可误判为
“恢复成功”。本轮改为四个独立阶段、两个独立标记空间：

* 断网前：`HTTP=200`、`HTTPS=200`，证明基线连通。
* 断网期：`DOWNDNS` / `DOWNHTTP` / `DOWNHTTPS`（QEMU monitor `set_link nic off` 后重测）。
* 恢复期：`REIP`、`REDNS`、`REHTTP`、`REHTTPS`（`set_link nic on` 并重测）。
* `network_recovery` 变为 PASS 的必要条件：`LINKDOWN_CARRIER=0` **且** `LINKUP_CARRIER=1` **且**
  `REIP` 为私网 IPv4 **且** `REDNS` 为 IPv4 **且** `REHTTP=200` **且** `REHTTPS=200`。
  断网前的结果不再计入恢复判定。`network_tcp_http`、`network_https_tls`、`network_recovery`
  三项均进入 REQUIRED。

新增 `classify_failures()`：输出 DHCP/路由/DNS/TCP/TLS/HTTP/恢复超时/外部网络阻断等诊断项，
状态为 PASS/FAIL/NOT_VERIFIED，作为**非必需**诊断记录，不冒充验收结果。

## 发现的真实缺陷与修复

真实串口日志中，诊断器把命令回显 `printf 'REHTTP=%{http_code}\n'` 当成结果值，且一度因终端转义前缀
导致诊断 FAIL 与 REQUIRED PASS 同时出现。最终实现逐行剥离 ANSI 控制码后做行首匹配，并拒绝以 `%`
开头的值（格式串回显），同时对路由检测采用宽松匹配。新增测试
`test_noisy_serial_prefixes_do_not_contradict_diagnostics` 覆盖 `\x1b[?2004l` 前缀与
`%{http_code}` / `%s` 回显。修复后对保存的串口日志重算，8 项诊断全部 PASS，与 REQUIRED 结论一致。

## 实际运行结果（真实 QEMU/UEFI）

命令：`tools/qemu_runtime_probe.py --iso build/iso/lxos-0.2.0-dev-amd64.iso --output-dir build/iso/runtime-evidence --timeout 120`。

`build/iso/runtime-evidence/runtime-evidence.json`：`overall = PASS`，8 项 REQUIRED 全部 PASS：
`xfce_desktop`、`chinese_display`、`chinese_input_environment`、`network_connectivity`、
`runtime_services`、`network_tcp_http`、`network_https_tls`、`network_recovery`。
恢复期确实拿到了新的 DHCP 地址、DNS 解析、HTTP 200 与 HTTPS 200；诊断项在最终代码下与结论一致。

## 限制

该证据证明的是**当前历史 ISO**在 QEMU 中的网络行为；它不能替代云端构建产物的验证，也不能证明
真实物理网卡/不同网络条件下的恢复。按证据粒度如实记录，不扩大结论。
