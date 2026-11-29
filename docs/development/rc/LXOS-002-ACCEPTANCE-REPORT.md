# LXOS-002 验收报告（0.2.0-dev）

报告日期：2026-11-29（UTC）
仓库：`/home/yao/lxos`，分支 `main`。
审计时 HEAD 为 `1ebc8ef841062543b0497ff9d3978dbb1f0f0f9d`（工作树干净）；
LXOS-002 整改已提交为 `5a2b1c7bd670c4ed586ef07de12ab332a4bc0218` 并推送到 `origin/main`。
该提交同时是 LXOS-003 的审计基线；LXOS-003 的进一步整改见
[专项验收目录](LXOS-003/00-LXOS-003-MASTER-ACCEPTANCE.md)。

## 1. 结论摘要

| 项目 | 状态 |
| --- | --- |
| 先审计、后开发 | PASS |
| 不修改宿主机（无 apt install / 无 /etc、DNS、GRUB、内核、systemd 改动） | PASS |
| Live Build 配置、脚本、测试与文档实现 | PASS |
| Python 质量门禁（lint/format/mypy/测试/项目与文档检查/包构建） | PASS |
| 真实 ISO 构建 | **PASS（LXOS-003 阶段补测）** |
| QEMU / UEFI 启动 | **PASS（LXOS-003 阶段补测，五阶段）** |
| 桌面与中文运行时验证 | **NOT_TESTED（需交互式会话证据）** |
| 最终完成条件（实际可启动 ISO + 真实测试 + 完整验收报告） | **技术验收满足；发布前仍需交互式取证与 Actions 实跑** |

LXOS-002 执行期未生成 ISO（见下文历史记录）；在 LXOS-003 后续阶段，用户明确授权安装缺失
组件，真实 ISO 已构建并通过结构验证与 QEMU/UEFI 五阶段启动验证。最终 ISO 文件名、大小与
SHA256 见第 6 节及 [LXOS-003 主验收报告](LXOS-003/00-LXOS-003-MASTER-ACCEPTANCE.md)。

## 2. 环境事实（只读检查）

- 主机：Debian 13 trixie 13.8，x86_64；用户 `yao`（uid 1000，sudo 组）。
- 网络：`deb.debian.org` HTTP 200；磁盘约 26 GiB 可用；内存约 7.7 GiB（可用约 0.9 GiB）；
  `/dev/kvm` 存在且可访问。
- 缺失：`lb`、`debootstrap`、`xorriso`、`mksquashfs`、`qemu-system-x86_64`、OVMF。
- 因此 `./scripts/build/lxos-check-build-env` 输出 `Status: FAIL`（预期结果），逐项列出缺失工具；
  该脚本只读，未安装任何软件、未修改任何系统配置。

## 3. 任务完成情况

| 任务 | 内容 | 状态 |
| --- | --- | --- |
| 初始审计 | `docs/development/LXOS-002-INITIAL-AUDIT.md` | PASS |
| A 配置入口 | `auto/config` / `auto/build` / `auto/clean`，含 `--check` | PASS |
| B 包清单 | 五份清单，包名按 trixie 官方仓库核实、跨清单无重复 | PASS |
| C 桌面 | XFCE + LightDM 自动登录 + Firefox ESR | PASS（配置层） |
| D 中文 | zh_CN.UTF-8、Noto CJK、Fcitx5 + 拼音 | PASS（配置层） |
| E 网络/音频 | NetworkManager、wpasupplicant、PipeWire | PASS（配置层） |
| F Live 用户安全 | `noroot`、无免密 sudo、无 SSH server/密钥、root 锁定 | PASS（配置层） |
| G ISO UEFI+BIOS | syslinux + grub-efi、iso-hybrid、zstd squashfs | PASS（配置层） |
| H 构建脚本 | 六个 `scripts/build/lxos-*` 脚本 | PASS |
| I 元数据 | `build-info.json`、txt/json 软件包清单（真实 dpkg status） | PASS（脚本/单元验证） |
| J 结构校验 | `iso_check.py` + `validation-report.json`，运行时项 NOT_TESTED | PASS（当时的合成 ISO 单测；LXOS-003 已改为 xorriso 真实结构检查，旧字节标记测试不再作为文件存在证据） |
| K QEMU 测试 | 五个测试脚本，缺工具返回 BLOCKED 且退出非零 | PASS（脚本实现）/ BLOCKED（运行） |
| L Python 工具 | `iso_check.py`、`build_info.py`、`package_manifest.py`、`lxos_meta.py` | PASS |
| M 单元测试 | 六个 `tests/build/` 文件 + 一个集成测试 | PASS |
| N Makefile/CI | 七个 ISO 目标、CI 扩展、手动 `iso-build.yml` | PASS |
| O 文档 | 架构 x2、构建/QEMU/包审计/验收/构建说明、README/CHANGELOG | PASS |
| P 构建产物隔离 | `.gitignore`、固定路径清理、realpath 校验 | PASS |
| Q 真实 ISO 构建 | 需 root + live-build 依赖 | **BLOCKED** |
| R 真实 QEMU 启动测试 | 需 QEMU + OVMF + 真实 ISO | **BLOCKED** |

## 4. 已实际执行的验证

- `bash -n`：全部 shell 脚本、hooks、auto 脚本语法检查通过。
- `python tools/{build_info,package_manifest,iso_check}.py --help`：通过。
- `./config/live-build/auto/config --check`：PASS，输出包含 trixie/amd64/iso-hybrid、
  syslinux grub-efi、`noroot username=lxos`、版本 `0.2.0-dev`。
- `./scripts/build/lxos-check-build-env`：FAIL（缺工具，预期），磁盘检测已修正为 26GiB。
- `.venv/bin/python -m pytest`：**48 passed, 2 skipped**（集成测试因 `lb` 缺失而显式跳过，记为 SKIPPED 而非 PASS）。
- `make PYTHON=.venv/bin/python check`：**PASS**（lint / ruff format --check / mypy / 测试 /
  project-check / doc-check / Python 包构建 / package-check 全部通过）。
- `make iso-config-check`：PASS（当时的静态检查；LXOS-003 已将静态检查改名为
  `make iso-static-check`，`make iso-config-check` 现在执行真实 `lb config`，无 `lb` 时为 BLOCKED）；
  `make build-env-check`：FAIL（缺工具，预期）。

**注意**：以上均为静态/单元/合成 ISO 验证。它们不能替代真实 ISO 构建与启动。

## 5. 阻塞项与人工解决步骤

必须由维护者显式执行（本任务禁止 AI 静默修改宿主机）：

```sh
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  live-build debootstrap xorriso squashfs-tools qemu-system-x86 ovmf
```

安装后依次执行：

```sh
make iso-config-check
make build-env-check
make iso-build ISO_BUILD_ARGS="--with-sudo"
make iso-validate
make iso-test
```

只有当 `make iso-build` 生成 `build/iso/lxos-0.2.0-dev-amd64.iso`、
`make iso-validate` 为 PASS 且 `make iso-test` 真实启动到 XFCE 后，才能把 Q/R 改为 PASS，
并在第 6 节填入真实 ISO 文件名、大小与 SHA256。

## 6. 真实复验结果记录（LXOS-003 阶段补充）

| 项目 | 结果 |
| --- | --- |
| ISO 文件名 | `build/iso/lxos-0.2.0-dev-amd64.iso` |
| ISO 大小 | 1137246208 字节 |
| SHA256 | `f8e9754d11c5bf4b6cf6c896f3c588c7d2162e78cc37021e07366c8d9ecd1752` |
| Debian 基础 / 内核版本 | Debian 13 Trixie / `6.12.118+deb13-amd64`（串口日志） |
| XFCE 版本 | 包清单已安装；交互式会话版本显示 NOT_TESTED |
| 中文显示 / Fcitx5 输入 | 包与 locale 已在镜像中；运行时 NOT_TESTED |
| 网络 / 浏览器 | systemd 日志显示 NetworkManager 启动；连通性 NOT_TESTED |
| QEMU/UEFI 启动 | PASS：`build/iso/canonical-qemu/reports/qemu-iso.json`，五阶段全 PASS |

## 7. 风险与注意事项

- 当前主机可用内存约 0.9 GiB，swap 接近耗尽；即使安装依赖，完整构建也可能因 OOM 失败，
  建议在更高内存的专用构建机或 CI runner 上执行。
- `LXOS_UEFI_SECURE_BOOT=disable` 是为了兼容通用 Live ISO 引导；若需 Secure Boot，
  应在 0.3 中单独评估签名链，而不是直接开启。
- `noroot` 依赖 live-config 行为；真实镜像中应通过 QEMU 核实 sudo 组与 root 状态。
- CI `iso-build.yml` 在临时 runner 上显式安装依赖并上传产物，不会触发发布、打标签或推送。

## 8. 0.3 建议

1. 在具备依赖与充足内存的环境中完成真实构建与 QEMU/UEFI 测试，回填第 6 节；
2. 增加可复现构建（时间戳与镜像字节级对比）与镜像内审计脚本；
3. 引入安装器（debian-installer / Calamares）与持久化存储方案；
4. 对 Secure Boot、固件与非自由固件策略做专项 ADR；
5. 把桌面/IME 截图与无障碍检查纳入自动化，但始终以真实运行证据为准。

## 9. 本轮新增/修改文件（摘要）

- 修改：`VERSION`、`Makefile`、`.gitignore`、`README.md`、`CHANGELOG.md`、
  `pyproject.toml`、`.github/workflows/ci.yml`、`build/README.md`；
- 新增 Live Build 配置：`config/live-build/`（auto、package-lists、includes.chroot、hooks、README）；
- 新增脚本：`scripts/build/lxos-*`、`scripts/test/lxos-*`；
- 新增工具：`tools/lxos_meta.py`、`tools/build_info.py`、`tools/package_manifest.py`、`tools/iso_check.py`；
- 新增测试：`tests/build/`（6 个测试文件 + `__init__.py`）、`tests/integration/test_live_build_integration.py`；
- 新增 CI：`.github/workflows/iso-build.yml`；
- 新增文档：本目录下初始审计、构建指南、QEMU 指南、包审计、验收报告，
  `docs/architecture/LXOS_0.2_SYSTEM_BASE.md`、`LXOS_LIVE_BUILD_ARCHITECTURE.md`、
  `docs/releases/LXOS-0.2.0-dev-BUILD-NOTES.md`。

未执行 `git commit` / `git push`（用户未要求）。
