# LX OS Live Build 架构

## 1. 数据流

```
VERSION ──> auto/config --check (静态) ──> config/live-build/config/
          └─> lxos-check-live-build-config (真实 lb config) ──> 构建配置树
                                                  ├─ package-lists/*.list.chroot
                                                  ├─ includes.chroot/
                                                  └─ hooks/{normal,live}/*.hook.chroot
                                                           │
                                                  lb build (root)
                                                           │
                                              config/live-build/*.iso
                                                           │
                                   lxos-build-iso 复制到 build/iso/ 规范命名
                                                           │
                       build-info.json / package-manifest.* / validation-report.json
                                                           │
                                   lxos-test-iso / -uefi / -live / -desktop / -chinese
```

## 2. 配置入口

- `config/live-build/auto/config`：唯一生成 `lb config` 参数的位置。锁定发行版、架构、
  镜像类型、引导器与压缩方式；只接受经过白名单校验的环境变量覆盖。其 `--check` 模式
  **只做静态检查**（输出 `Static config check: PASS` 与 `live_build_config = NOT VERIFIED`），
  不执行也不声称 `lb config` 成功。
- `scripts/build/lxos-check-live-build-config`：真实 Live Build 配置验证层。先运行静态检查，
  再实际执行 `lb config`，分别记录 `static_config_check` 与 `live_build_config_check`；
  缺少 `lb` 时记录 BLOCKED 并以退出码 2 返回，绝不把静态 PASS 当作真实配置 PASS。
- `config/live-build/auto/build`：调用 `lb build`，要求显式 `LXOS_ALLOW_ROOT=1`；
  使用 `PIPESTATUS` 保留 `lb` 的真实退出码。
- `config/live-build/auto/clean`：只在本目录内执行 `lb clean`，支持 `--cache`/`--purge`。

验证层次互不替代：`static_config_check`（文件/参数）、`live_build_config_check`（真实 `lb config`）、
`live_build_execution`（真实 ISO 构建）、`iso_artifact_validation`（xorriso 结构）、
`qemu_uefi_boot_test` 与 `live_system_boot_test`（真实启动证据）。上一层 PASS 不能推导下一层 PASS。

## 3. 包清单策略

五个清单文件分别描述基础系统、桌面、中文、网络与工具，包名均经 Debian 13 官方仓库核实：
`polkitd`（非 polkit）、`bind9-dnsutils`（非 dnsutils）、`fcitx5-config-qt`
（非 fcitx5-configtool）、`fcitx5-frontend-gtk3/gtk4`（不存在 fcitx5-gtk）。
`locales` 只出现在中文清单中，避免跨清单重复。

## 4. 身份与安全钩子

- `0010-lxos-identity.hook.chroot`：用 `auto/config` 生成的版本/提交文件写入
  `/etc/lxos-release`；不触碰 Debian 的 `/etc/os-release`。
- `0020-lxos-locale-timezone.hook.chroot`：生成 zh_CN.UTF-8，设置 Asia/Shanghai。
- `0030-lxos-security.hook.chroot`：锁定 root口令、清理 SSH host key、历史、machine-id 与 apt 列表。
- `0100-lxos-live-finalize.hook.chroot`（live 阶段）：删除 live 用户的 sudoers 片段，
  确保用户不在 sudo 组，并为该用户准备 Fcitx5 配置。

## 5. 产物与元数据

- 规范 ISO 名：`lxos-<VERSION>-amd64.iso`，由 `lxos-common` 派生，不在多处硬编码。
- `build-info.json`：产品、版本、Debian 基础、代号、架构、UTC 时间、构建 ID、真实 Git 提交、
  构建类型、live-build 版本；构建 ID/版本占位符会被拒绝。
- `package-manifest.txt/json`：**只从真实 chroot 的 dpkg status 生成**；计划清单永远不能
  冒充已安装包列表。
- `validation-report.json`：结构检查使用 PASS/FAIL/WARN/NOT_TESTED；运行时项目一律 NOT_TESTED，
  绝不使用模拟值冒充 PASS。

## 6. 构建安全约束

- 不运行 `lb config --apt-secure false`；不添加第三方镜像；不注入任何用户提供的删除路径。
- `lxos-clean-build` 只接受固定路径，并经过 `realpath` 校验后清理 `build/` 内产物。
- 测试脚本在 QEMU/OVMF 缺失时返回 BLOCKED，而非 0/PASS。
