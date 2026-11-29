# LXOS-005 网络与故障恢复验证报告

## 1. 结论

| 项目 | 状态 | 证据 |
|---|---|---|
| 网卡与 DHCP | PASS | `ens3` 取得私网地址 `10.0.2.15/24` |
| 默认路由 | PASS | `default via 10.0.2.2` |
| DNS | PASS | `getent hosts deb.debian.org` → `198.18.0.170` |
| TCP/HTTP | PASS | `curl http://deb.debian.org/` → `HTTP=200` |
| HTTPS/TLS | PASS | `curl https://deb.debian.org/` → `HTTPS=200`，TLS 校验开启 |
| 断链恢复 | PASS | QEMU monitor `set_link` down/up，`carrier` 0→1，DHCP/DNS 恢复 |
| 浏览器网页访问 | **NOT VERIFIED** | 未在 guest 图形浏览器中执行页面加载 |

所有测试均在**隔离 QEMU 虚拟机**内进行，未改动宿主机网络配置。

## 2. 取证方式

`tools/qemu_runtime_probe.py` 启动真实 ISO 后：

- 串口以文档化 live 用户登录，执行只读命令：`ip -4 addr show scope global`、`ip route`、`getent hosts deb.debian.org`、`curl -sS -o /dev/null -w 'HTTP=%{http_code}' http://deb.debian.org/`、`curl -sS -o /dev/null -w 'HTTPS=%{http_code}' https://deb.debian.org/`；
- 断链恢复不使用 guest `ip link`（live 用户无 CAP_NET_ADMIN），改用 QEMU HMP：解析 `info network` 找到 NIC `e1000.0`，执行 `set_link e1000.0 off` / `on`，guest 侧分别读取 `/sys/class/net/ens3/carrier`，恢复后再取 DHCP 地址与 DNS；
- 记录 `network_tcp_http`、`network_https_tls`、`network_recovery` 三项附加证据，均不伪造 PASS。

报告：`build/iso/runtime-evidence/runtime-evidence.json`；串口日志：`runtime-serial.log`。
本轮 `PROBE_RC=0`，`overall=PASS`，八项检查（含五项必需）全部 PASS。

## 3. 边界

- 未测试断网超过 DHCP 租期、DNS 服务器故障、代理、IPv6、Wi-Fi、物理硬件。
- 浏览器页面渲染与交互仍未验证；curl 成功不等于浏览器可用。

@1037@