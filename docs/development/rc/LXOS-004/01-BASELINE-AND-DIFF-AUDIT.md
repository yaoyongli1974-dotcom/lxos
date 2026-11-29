# LXOS-004 基线与差异审计

## 1. Git 基线（已执行验证）

| 项目 | 值 |
|---|---|
| 仓库 | `/home/yao/lxos` |
| 分支 | `main` |
| 期望基线 | `6944cd9d1f3e9a696ffc39c74925e0d81ed95e5c` |
| 实际 HEAD | `6944cd9d1f3e9a696ffc39c74925e0d81ed95e5c` |
| `origin/main` | 与本地 HEAD 一致 |
| 工作区 | 干净（审计开始时 `git status --short` 无输出） |
| 基线之后提交 | 无 |

执行命令：

```bash
git status --short
git branch --show-current
git rev-parse HEAD
git log -8 --oneline --decorate
git remote -v
git show --stat --oneline 6944cd9d1f3e9a696ffc39c74925e0d81ed95e5c
```

基线提交为 LXOS-003 的技术验收提交，包含 54 个文件变更。本任务在该基线上继续，不使用
`git reset --hard` / `git clean -fdx`，不覆盖既有修改。

## 2. 环境与已存在产物

| 项目 | 实测 |
|---|---|
| Kernel | `Linux Debian-PC 6.12.118+deb13-amd64` |
| OS | Debian GNU/Linux 13 trixie 13.8，x86_64 |
| `lb` | `/usr/bin/lb` |
| `xorriso` | `/usr/bin/xorriso` |
| `unsquashfs` | `/usr/bin/unsquashfs` |
| `qemu-system-x86_64` | `/usr/bin/qemu-system-x86_64` |
| `fc-list` / `fc-match` | `/usr/bin/fc-list`、`/usr/bin/fc-match` |
| `/dev/kvm` | 存在 |
| 内存 | 7.7Gi 总，3.6Gi 可用 |
| `/home` 磁盘 | 46G 总，21G 可用（52% 使用） |

规范 ISO：

- `build/iso/lxos-0.2.0-dev-amd64.iso`
- 大小：`1137246208` bytes
- SHA256：`f8e9754d11c5bf4b6cf6c896f3c588c7d2162e78cc37021e07366c8d9ecd1752`
- `build-info.json`、`package-manifest.json`、`validation-report.json`、`.sha256` 均存在
- 已复核 `sha256sum -c` 成功

图形测试环境探测：

- 宿主机 `DISPLAY=:0.0`；`xdotool`、`import`、`convert`、`xfce4-screenshooter` 存在。
- `Xvfb`、`x11vnc`、`wmctrl`、`socat`、`vncdotool` 不存在。
- 本任务不修改宿主机图形配置，不全局安装图形依赖；优先使用 QEMU monitor `screendump`
  与串口登录进行运行时证据采集。

## 3. 差异矩阵（审计中）

差异矩阵将在本轮代码审查完成后补充，覆盖：

- 软件供应链来源证据模型（S0–S4）。
- El Torito / EFI 启动映像结构检查。
- 验收报告单一事实源。
- GitHub Actions 实际执行与产物留存。
- XFCE / 中文 / 网络运行时验证。

## 4. 执行边界

- 不删除既有测试、不降低断言、不绕过质量门禁。
- 不把下载 URI 当签名验证证据，不把 EFI 文件存在当 El Torito PASS。
- 不把软件包已安装当桌面已运行，不把文本登录当 XFCE PASS。
- 不伪造 CI、ISO、QEMU、桌面截图或测试日志。
- 不擅自修改宿主机系统配置或安装全局依赖。
- 不推送、不建 Tag、不发布 Release，除非用户明确授权。
