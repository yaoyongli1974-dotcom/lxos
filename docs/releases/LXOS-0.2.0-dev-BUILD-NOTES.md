# LX OS 0.2.0-dev 构建说明

## 1. 版本与来源

版本号 `0.2.0-dev` 来自仓库根 `VERSION`，是唯一版本源。构建元数据（ISO 文件名、
`build-info.json`、`/etc/lxos-release`）全部在构建时从该文件派生，不在多处硬编码。

## 2. 本轮新增

- Debian 13 trixie amd64 Live Build 配置（`config/live-build/`）：五份软件包清单、
  XFCE/LightDM 自动登录、zh_CN.UTF-8 + Noto CJK + Fcitx5、NetworkManager、PipeWire；
- `noroot username=lxos`：Live 用户无免密 sudo，root 锁定，无 SSH server 与密钥；
- 六个构建脚本与五个测试脚本，以及 `build-info.json`、软件包清单与结构校验工具；
- Makefile 七个 ISO 目标、扩展 CI 与手动触发的 `iso-build.yml` 工作流；
- 本轮审计、构建指南、QEMU 指南、软件包审计与验收报告。

## 3. 构建状态

**BLOCKED**：宿主机缺少 `lb`、`debootstrap`、`xorriso`、`mksquashfs`、`qemu-system-x86_64`
与 OVMF。任务禁止静默安装系统依赖或修改宿主机配置，因此未执行真实 ISO 构建与启动测试。
本说明**不声称**存在任何 ISO 产物。

## 4. 何时可以宣称完成

仅在以下条件全部满足后，才能把 0.2.0-dev 记为"具备可启动 ISO"：

1. 维护者显式安装构建依赖；
2. `make iso-build` 成功生成 `build/iso/lxos-0.2.0-dev-amd64.iso` 与 SHA256；
3. `make iso-validate` 报告 PASS（运行时项允许 NOT_TESTED）；
4. `make iso-test` 真实启动到 XFCE 桌面且中文/IME/网络可用；
5. 验收报告更新为真实结果并附 ISO 文件名、大小与 SHA256。
