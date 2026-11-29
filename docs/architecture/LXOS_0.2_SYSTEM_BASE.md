# LX OS 0.2 系统基座设计

## 1. 目标

在 Debian Stable 13 "trixie" amd64 之上，构建一个可启动、可现场体验的 XFCE Live 系统，
默认简体中文环境，同时保持 Debian 上游身份与 APT 安全机制不变。

## 2. 基线与版本

| 项目 | 取值 | 来源 |
| --- | --- | --- |
| 产品 | LX OS | `tools/lxos_meta.py` |
| 版本 | `0.2.0-dev` | 仓库根 `VERSION`（唯一版本源） |
| Debian 基础 | 13 (trixie) | 已核实官方 13.8 |
| 架构 | amd64 / x86_64 | 首发目标 |
| 桌面 | XFCE | 轻量、低资源占用 |
| 显示管理器 | LightDM | 自动登录 Live 用户 |
| 语言 | zh_CN.UTF-8 | locale + Noto CJK + Fcitx5 |
| 构建方式 | Debian Live Build 1:20250505+deb13u1 | 官方 trixie 包 |

## 3. 系统分层

1. **Debian 用户态**：完全来自官方 `deb.debian.org/debian` 与
   `security.debian.org/debian-security`，`main` 组件，签名校验开启
   （`--apt-secure=true`），不引入第三方源。
2. **LX OS 身份层**：`/etc/lxos-release` 记录产品/版本/基础/架构/桌面/语言/提交；
   `/etc/os-release` 保持 Debian 原样，明确"基于 Debian"，不伪装成独立发行版。
3. **桌面层**：XFCE + LightDM 自动登录；Thunar、终端、电源/通知/任务管理等组件齐备；
   PipeWire 提供音频。
4. **中文层**：`locales` 生成 `zh_CN.UTF-8`，Noto CJK 字体，Fcitx5 + 拼音；
   通过 `/etc/environment`、`/etc/profile.d/`、`~/.xprofile` 注入输入法环境变量。
5. **Live 会话层**：`live-boot` + squashfs（zstd 压缩），syslinux（BIOS）与 grub-efi（UEFI），
   `noroot username=lxos`：Live 用户不在 sudo 组，root 密码锁定，不生成 SSH host key。
6. **网络层**：NetworkManager + wpasupplicant，仅客户端工具（openssh-client），
   不安装 SSH 服务端。

## 4. 安全边界

- 不设置免密 sudo，不在镜像中放入任何密钥、口令或 token。
- 不修改宿主机 `/etc`、DNS、GRUB、内核或 systemd；所有改动只发生在 live-build chroot 内。
- 不禁用 APT 签名校验，不添加非官方仓库。
- 构建产物全部位于仓库 `build/` 与 `config/live-build/build/`，且被 `.gitignore` 排除。

## 5. 与 0.1 的关系

0.1 建立工程基线（VERSION 单一源、Python 工具链、CI、文档）。0.2 在该基线上新增
Debian Live Build 配置、构建/校验/测试脚本与文档；`make check` 仍保持纯 Python 质量门禁，
ISO 相关目标独立，不会因为缺少 live-build/QEMU 而让常规门禁失败。
