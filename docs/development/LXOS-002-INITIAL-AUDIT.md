# LXOS-002 初始审计报告

- 任务编号：LXOS-002
- 审计阶段：Phase 0
- 审计日期：2026-11-29（UTC+8）
- 执行工具：OpenCode

## 1. 审计目的与方法

本报告在执行任何代码/配置改动**之前**生成，用于明确仓库真实状态、可复用资产、环境能力与风险。审计方式为直接读取仓库文件、查询 Git 元数据、查询本地 Debian 13 软件源元数据（只读，不安装任何软件包），以及对构建工具链做只读探测。

审计原则遵循 `docs/development/INITIAL_REPOSITORY_AUDIT.md` 与 `.opencode/rules/lx-os-development.md`：先审查、后修改；不删除既有实现；不虚报结果。

## 2. Git 状态（实测）

| 项目 | 实测值 |
|---|---|
| 仓库路径 | `/home/yao/lxos` |
| 当前分支 | `main` |
| HEAD Commit | `1ebc8ef841062543b0497ff9d3978dbb1f0f0f9d` |
| 上游分支 | `origin/main`（一致） |
| 工作区状态 | 干净（无未提交修改、无未跟踪文件） |

结论：工作区状态清晰，可以安全开始改造；禁止 rewrite history、force push、自动 push。

## 3. 目录与工程基础（实测）

仓库为典型 0.1 Engineering Foundation：

- 版本与元数据：`VERSION`、`pyproject.toml`、`CHANGELOG.md`
- 构建入口：`Makefile`
- Python 包：`src/lx_os/`（`__init__.py`、`project_info.py`）
- 工具：`tools/`（`project_check.py`、`doc_check.py`、`package_check.py`）
- 测试：`tests/unit/`（4 个测试文件），`tests/integration/README.md`
- CI：`.github/workflows/ci.yml`（Python 3.12 / 3.13 质量门禁）
- 文档：`docs/` 下 architecture / build / design / development / hardware / product / release / security
- 开发规范：`.opencode/rules/lx-os-development.md`、`CONTRIBUTING.md`、`CODING_STANDARDS.md`、`TESTING.md`、`QUALITY_GATES.md`
- 占位目录：`apps/`、`desktop/`、`packaging/`、`services/`、`build/`（仅有 README）
- 产物：`dist/` 中已有 0.1 的 wheel 与 sdist

**当前不存在**（实测）：

- `config/live-build/` 及任何 live-build 配置
- `scripts/build/`、`scripts/test/` 中的构建/测试脚本（`scripts/` 仅有 README）
- `tests/build/`、ISO 相关测试
- 任何 ISO、squashfs、kernel、initramfs 产物
- `.github/workflows/iso-build.yml`

## 4. 可复用资产

| 资产 | 复用方式 |
|---|---|
| `VERSION` 单一版本源 | 保留；仅将内容更新为 `0.2.0-dev`，所有脚本/工具读取该文件 |
| `src/lx_os/project_info.py` | 复用 `read_version_file()` / `get_project_info()`；不重写版本解析逻辑 |
| `Makefile` 既有目标 | 全部保留，仅追加 ISO 相关目标 |
| `ci.yml` 既有质量门禁 | 全部保留，仅追加轻量配置检查步骤 |
| `tools/project_check.py`、`doc_check.py`、`package_check.py` | 保留；新增工具与其并列，不修改既有行为 |
| `.gitignore` | 已忽略 `*.iso`、`*.img`、`build/*`（保留 README）、`dist/`、缓存；本任务只需补充少量条目 |
| `docs/build/BUILD_OVERVIEW.md`、`docs/architecture/TECHNICAL_BASELINE.md` | 作为新文档的事实来源引用，不覆盖 |
| `.opencode/rules/lx-os-development.md` | 作为执行约束；其中"构建 ISO 需明确批准"已由本任务书显式授权 |

## 5. 需要新增的内容

1. Debian Live Build 配置入口：`auto/config`、`auto/build`、`auto/clean`
2. 软件包清单：base / desktop / chinese / network / tools
3. Includes：`/etc/lxos-release`、hostname、locale、Live 用户 skel、LightDM 自动登录、fcitx 用户配置
4. Hooks：locale 生成、APT 缓存清理、Live Session 收尾、安全清理
5. 构建脚本：环境检查、构建、清理、ISO 校验、Build Info、Manifest
6. 测试脚本：QEMU/UEFI/Live/Desktop/Chinese 入口
7. Python 工具：`iso_check.py`、`build_info.py`、`package_manifest.py`
8. 自动化测试：`tests/build/` 6 个文件 + `tests/integration/` 1 个文件
9. 文档：构建架构、系统基线、构建指南、QEMU 指南、包审计、验收报告、Release Notes
10. CI：轻量检查步骤 + 独立 `iso-build.yml`
11. Makefile：7 个新目标
12. `.gitignore`：构建中间目录与报告条目

## 6. 需要修改的内容

- `VERSION`：`0.1.0-dev` → `0.2.0-dev`
- `Makefile`：追加目标，不删改原目标
- `.github/workflows/ci.yml`：追加步骤，不删改原步骤
- `README.md`：更新阶段与能力描述，明确"实际构建状态"而非计划状态
- `.gitignore`：补充 live-build 临时目录与测试产物
- `build/README.md`：更新用途说明（从"未实现"改为描述真实目录用途）
- `CHANGELOG.md`：追加 0.2.0-dev 条目

## 7. 重复/冲突检查

未发现与 Live Build 或 ISO 构建重复的实现。0.1 中的 `build/` 与 `docs/build/` 均为文档占位，与任务要求不冲突，直接在其基础上扩展。

需注意：`README.md` 与 `.opencode/rules/...` 中声明"ISO 构建未实现/需批准"，本任务书已明确授权 ISO 构建，但**环境的工具缺失构成实际阻断**（见第 9 节），不得据此把构建标记为 PASS。

## 8. 软件源与包名核实（实测，Debian 13 trixie）

本地软件源元数据来自官方 Debian，已逐项核实候选版本：

- `live-build` `1:20250505+deb13u1`、`debootstrap` `1.0.141`、`squashfs-tools` 4.6.1、`xorriso` 1.5.6
- `systemd` 257.13、`network-manager` 1.52.1、`xfce4` 4.20.1、`lightdm` 1.32.0
- `firefox-esr` 153.8.0esr（来源 `security.debian.org`，官方），`chromium` 156（亦来自官方 Debian security）
- `fonts-noto-cjk`、`fcitx5` 5.1.12、`fcitx5-chinese-addons`、`fcitx5-frontend-gtk3`、`fcitx5-frontend-qt5`
- `pipewire` / `pipewire-pulse` / `wireplumber`、`ovmf`、`qemu-system-x86`

发现并修正的包名问题：

- `polkit` / `policykit-1`：trixie 中无可用候选（transitional，Candidate `(none)`）；改用 `polkitd`
- `dnsutils`：Candidate `(none)`；改用 `bind9-dnsutils`
- `fcitx5-configtool`：Candidate `(none)`；改用 `fcitx5-config-qt`
- `fcitx5-gtk` 不存在；GTK 集成由 `fcitx5-frontend-gtk3`（及 gtk4 前端）提供
- `gvfs-fuse` 在 trixie 仍有候选，但作为可选，不作为必需

live-build 参数核实（从 `1:20250505+deb13u1` 的 `lb_config` 手册与脚本只读提取）：

- 合法参数：`--distribution`、`--architecture`、`--binary-image iso-hybrid`、`--system live`、`--initramfs live-boot`、`--initsystem systemd`、`--apt-secure true`、`--apt-recommends true`、`--debian-installer none`、`--source false`、`--image-name`、`--iso-volume`、`--iso-application`、`--iso-publisher`、`--ignore-system-defaults`、`--bootloaders`、`--uefi-secure-boot`、`--archive-areas`、`--mirror-*`、`--checksums sha256`
- **任务书示例中的 `--apt secure` 在本版本不合法**（本版本为 `--apt apt|apt-get|aptitude` + 独立 `--apt-secure true|false`）；已按真实版本修正为 `--apt apt` + `--apt-secure true`
- `--source-images` 与 `--source` 并存；关闭源码镜像使用 `--source false`

## 9. 构建与测试环境能力（实测）

| 检查项 | 实测结果 | 结论 |
|---|---|---|
| 宿主 OS | Debian GNU/Linux 13 (trixie) 13.8 | 满足 |
| 架构 | `x86_64` / amd64 | 满足 |
| 当前用户 | `yao`（uid 1000，sudo 组） | 非 root，符合最小权限要求 |
| `lb`（live-build） | **未安装** | BLOCKED |
| `debootstrap` | **未安装** | BLOCKED |
| `xorriso` / `mksquashfs` | **未安装** | BLOCKED |
| `qemu-system-x86_64` | **未安装** | BLOCKED（QEMU 启动测试） |
| OVMF | **不存在** `/usr/share/OVMF` | BLOCKED（UEFI 固件） |
| `/dev/kvm` | 存在（root:kvm 0660） | 具备 KVM 设备，但缺 QEMU |
| 磁盘可用 | 26 GB（`/home`） | 足够（ISO 构建需数 GB 缓存） |
| 内存 | 7.7 GiB 总量，1.1 GiB 当前可用，swap 接近耗尽 | WARN：构建期间需释放内存/增加 swap |
| 网络 | `deb.debian.org` 返回 200 | 满足 |
| 官方源元数据 | 本地可读，候选版本齐全 | 满足 |

**环境结论：** 当前环境**不具备**实际 ISO 构建与 QEMU 启动条件。依据任务书 3.3（不修改宿主机、不得静默安装软件包），OpenCode 不得自行 `apt install`。因此本轮必须：

- 完整交付配置、脚本、测试、文档与 CI；
- 环境检查脚本输出真实的 `FAIL`/`BLOCKED`；
- 提供依赖列表与人工安装命令；
- 在验收报告中将"实际 ISO 构建""QEMU 启动"明确标记为 `BLOCKED`，**不得记为 PASS**。

## 10. 风险清单

| 风险 | 等级 | 说明与缓解 |
|---|---|---|
| 构建工具缺失 | 高 | 提供 `docs/development/LXOS-002-BUILD-GUIDE.md` 依赖安装命令；脚本失败退出 |
| QEMU/OVMF 缺失 | 高 | 同上；测试脚本报告 BLOCKED 而非 PASS |
| 内存/swap 紧张 | 中 | 构建指南提示；环境检查输出 WARN |
| live-build 版本参数漂移 | 中 | 已针对 `1:20250505+deb13u1` 核实；配置脚本校验参数并支持 `--check` |
| 第三方源污染 | 中 | 默认官方 Debian 源；配置中显式设置 mirror；禁止 `--apt-secure false` |
| 中文输入法初始化 | 中 | 通过 skel + hooks 预置 fcitx5 环境；QEMU 阶段需实测（本轮 BLOCKED） |
| Live 用户自动登录安全 | 中 | 仅 Live Session autologin；root 锁定；不开启 SSH Server；不写入宿主机身份 |
| 大文件误提交 | 中 | `.gitignore` 补充；交付前检查 |

## 11. 实施计划

1. Phase 0：本报告（本文件）— 已完成
2. Phase 1：Live Build 配置基础与配置检查（`--check` 可在无 lb 环境验证）
3. Phase 2：Debian 13 基础系统包清单、系统身份、hostname、时区
4. Phase 3：XFCE、LightDM 自动登录、浏览器
5. Phase 4：中文 Locale、字体、Fcitx5
6. Phase 5：构建脚本、ISO 校验、Build Info、Manifest（实际构建标记 BLOCKED）
7. Phase 6：QEMU 测试脚本（实际启动标记 BLOCKED）
8. Phase 7：CI 改造与独立 ISO Workflow
9. Phase 8：文档体系与验收报告（真实状态）

每阶段执行：`bash -n`（shell）、`pytest`/`ruff`/`mypy`（Python）、配置检查脚本；禁止一次性生成未经验证的大批文件。
