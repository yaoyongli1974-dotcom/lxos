# config/live-build — Debian Live Build 配置

本目录是 `debian-live` 的构建根，所有操作都限制在此目录及仓库的 `build/` 输出目录内。
配置只使用 Debian 官方源，不使用任何第三方仓库，不关闭包签名验证。

## 关键文件

- `auto/config`：生成 `lb config` 参数；`--check` 可在无 `lb` 的环境中只校验配置。
  锁定 Debian 13 `trixie` / `amd64` / `iso-hybrid` / squashfs+zstd / syslinux+grub-efi。
  唯一版本来源是仓库根的 `VERSION`；`--bootappend-live` 使用 `noroot username=lxos`，
  因此 Live 用户**没有免密 sudo**，root 密码被锁定，不生成 SSH host key。
- `auto/build`：仅在显式 `LXOS_ALLOW_ROOT=1` 时执行 `lb build`（live-build 的 chroot
  阶段需要 root）；保留 `lb` 的真实退出码并写入日志。
- `auto/clean`：`lb clean` / `--cache` / `--purge`，只允许在本目录执行。
- `config/package-lists/*.list.chroot`：五个软件包清单（基础、桌面、中文、网络、工具），
  包名均按 Debian 13 官方仓库核实。
- `config/includes.chroot/`：直接写入镜像的文件（hostname、LightDM 自动登录、
  zh_CN.UTF-8 与 Fcitx5 环境、APT 安全策略、fcitx5 默认配置）。
- `config/hooks/normal/`、`config/hooks/live/`：chroot 内执行的身份、locale/时区、
  安全加固与 Live 收尾钩子。
- `build/`：live-build 自身的工作目录（与仓库根的 `build/` 输出目录不同）。

## 环境覆盖（均已校验）

`LXOS_DEBIAN_MIRROR`、`LXOS_SECURITY_MIRROR`（仅允许 `http(s)://*.debian.org`）、
`LXOS_BOOTLOADERS`、`LXOS_UEFI_SECURE_BOOT`、`LXOS_CACHE`、`LXOS_VERBOSE`。
不允许通过环境变量注入任意 `lb` 参数或第三方源。

## 常用命令

```sh
./auto/config --check          # 只读校验，不需要 lb
make build-env-check           # 只读检查构建依赖
make iso-config-check          # 等价于上面的 --check
make iso-build                 # 实际构建（需要 lb/root；缺失时 BLOCKED）
make iso-clean                 # 安全清理
```

实际构建步骤、依赖安装命令与已知阻塞见 `docs/development/LXOS-002-BUILD-GUIDE.md`。
