# LX OS 0.2 QEMU / UEFI 测试指南

本指南描述如何在**真实 ISO 存在**的前提下进行启动验证。当前环境缺少 QEMU 与 OVMF，
因此所有启动测试的状态均为 BLOCKED/NOT_TESTED，详见
[验收报告](rc/LXOS-002-ACCEPTANCE-REPORT.md)。

## 1. 依赖（人工安装）

```sh
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  qemu-system-x86 ovmf
```

OVMF 候选路径（脚本按顺序探测）：

- `/usr/share/OVMF/OVMF_CODE.fd`
- `/usr/share/OVMF/OVMF_CODE_4M.fd`
- `/usr/share/ovmf/OVMF.fd`

KVM 加速要求 `/dev/kvm` 可读可写；不可用时脚本会回退到 TCG（较慢）或返回 BLOCKED。

## 2. 测试入口

```sh
./scripts/test/lxos-test-iso        # UEFI 启动、串口日志、180s 超时
./scripts/test/lxos-test-uefi       # UEFI 专项
./scripts/test/lxos-test-live       # Live 会话证据
./scripts/test/lxos-test-desktop    # XFCE 桌面截图（需要截图工具）
./scripts/test/lxos-test-chinese    # 中文包清单与运行时 IME
```

或直接 `make iso-test`。每个脚本写 `build/test/reports/*.json`，整体状态为
PASS / PARTIAL / FAIL / BLOCKED，逐项为 PASS / WARN / FAIL / NOT_TESTED。

## 3. 典型手工验证命令

```sh
qemu-system-x86_64 \
  -m 2048 -smp 2 -enable-kvm \
  -bios /usr/share/OVMF/OVMF_CODE.fd \
  -cdrom build/iso/lxos-0.2.0-dev-amd64.iso \
  -vnc :55 -serial file:build/test/qemu/serial.log
```

启动后在 VNC 中观察：GRUB 菜单 → Live 用户自动登录 → XFCE 桌面 →
中文显示 → Fcitx5 切换 → NetworkManager → Firefox → 关机/重启。

## 4. 结果分级原则

- 只有真实观察到内核启动、live-boot 挂载和桌面环境，才记对应项为 PASS；
- 无法从 ISO 文件本身证明的项目（UEFI 启动、GRUB 菜单、Live 会话、
  XFCE 桌面、中文渲染、中文输入、网络、浏览器、关机重启）在结构校验中一律 NOT_TESTED；
- 工具缺失 → BLOCKED；工具存在但启动失败/超时 → FAIL；绝不把超时或缺失记为 PASS。
