# LX OS 0.2 ISO 构建指南

本指南描述**真实**的 Debian 13 Live ISO 构建流程。当前工作环境的构建阻塞状态见
[验收报告](rc/LXOS-002-ACCEPTANCE-REPORT.md)；本文件不声称已经产出 ISO。

## 1. 前置条件

- Debian 13 trixie amd64 构建机（或 GitHub Actions `ubuntu-24.04` 临时 runner）；
- 至少 15 GiB 可用磁盘、2 GiB 可用内存；本机 `/dev/kvm` 可用（QEMU 加速）；
- 能够访问 `deb.debian.org` 与 `security.debian.org`；
- 普通用户具备 `sudo` 权限；live-build 的 chroot 阶段必须使用 root。

**任务约束**：不得静默修改宿主机。以下命令必须由维护者在明确知情的情况下手动执行；
AI/脚本不会自动安装系统包、修改 `/etc`、DNS、网络、GRUB、内核或 systemd。

## 2. 显式安装依赖（需人工执行）

在 Debian 13 上：

```sh
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  live-build debootstrap xorriso squashfs-tools \
  qemu-system-x86 ovmf
```

验证：

```sh
lb --version
debootstrap --version
xorriso --version
mksquashfs -version
qemu-system-x86_64 --version
```

## 3. 只读预检（无需 root）

```sh
make iso-static-check      # 静态配置检查，不需要 lb；绝不表示 lb config 已执行
make iso-config-check      # 真实 lb config 验证；缺 lb 时 BLOCKED（退出码 2）
make build-env-check       # 检查 lb/磁盘/内存/网络；缺依赖时 FAIL 并列出原因
```

两级检查严格分离：`iso-static-check` 只验证文件、参数与清单，输出
`Static config check: PASS` 与 `live_build_config = NOT VERIFIED`；
`iso-config-check` 通过 `scripts/build/lxos-check-live-build-config` 实际调用
`lb config`，把 `static_config_check`、`live_build_config_check`、日志路径和
`live_build_execution = NOT VERIFIED` 写入
`build/test/reports/live-build-config.json`。静态 PASS 不会报告为真实 Live Build 配置成功。

`lxos-check-build-env` 是只读的：不安装、不更改任何系统状态。当前机器输出为
`Status: FAIL`，原因是缺少 `lb`、`debootstrap`、`xorriso`、`mksquashfs`。

## 4. 执行构建

```sh
make iso-build ISO_BUILD_ARGS="--with-sudo --clean"
```

脚本会依次执行：环境检查 → `auto/clean` → `auto/config` →
`sudo -n env LXOS_ALLOW_ROOT=1 ... auto/build` → 定位真实 ISO →
复制为 `build/iso/lxos-<VERSION>-amd64.iso` → 写 `*.sha256` →
生成 `build-info.json` → 从真实 chroot dpkg status 生成软件包清单 →
结构校验（失败则返回非零）。

若以 root 在专用构建环境中运行，可显式设置 `LXOS_ALLOW_ROOT=1` 并省略 `--with-sudo`。

## 5. 产物

成功时 `build/iso/` 下应包含：

- `lxos-<VERSION>-amd64.iso`（实际生成，非占位符）
- `lxos-<VERSION>-amd64.iso.sha256`
- `build-info.json`
- `package-manifest.txt` / `package-manifest.json`
- `validation-report.json`
- `build.log`

## 6. 校验与测试

```sh
make iso-validate
make iso-test                       # QEMU/UEFI 启动
./scripts/test/lxos-test-uefi
./scripts/test/lxos-test-live
./scripts/test/lxos-test-desktop
./scripts/test/lxos-test-chinese
```

QEMU 缺失时测试返回 BLOCKED，绝不记为 PASS。详见
[QEMU 测试指南](LXOS-002-QEMU-TEST-GUIDE.md)。

## 7. 清理

```sh
make iso-clean                     # 交互式确认，只清理 config/live-build 工作区
./scripts/build/lxos-clean-build --logs --yes   # 只清理 build/ 下日志
```

禁止传入用户提供的删除路径；脚本对 `build/` 之外的路径一律拒绝。

## 8. 已知阻塞

当前环境无法完成第 4 步：缺少 live-build 等工具，且任务明确禁止在未授权情况下修改
宿主机。依赖项由维护者按第 2 节手动安装后，才能执行真实构建与 QEMU 测试。
CI 工作流 `.github/workflows/iso-build.yml` 在临时 runner 上显式安装依赖后执行完整流程。
