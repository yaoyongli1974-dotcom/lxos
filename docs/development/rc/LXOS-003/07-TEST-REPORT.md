# LXOS-003 测试与质量门禁报告

## 1. 执行环境

- Python：`.venv/bin/python`（3.13.5，含 pytest 9.2.0、Ruff、mypy、build）；
- 系统 `python3` 不含 pytest/Ruff/mypy，所有命令均使用 `.venv/bin/python`；
- 首轮代码整改执行时间：`2026-11-29T13:21Z` 起；
- 真实构建/验证补充执行时间：`2026-11-29T14:00Z`–`15:30Z`；
- 基线 Commit：`5a2b1c7bd670c4ed586ef07de12ab332a4bc0218`；
- 用户明确批准为本任务安装缺失组件，已安装 `live-build debootstrap xorriso squashfs-tools qemu-system-x86 ovmf`，未修改宿主机 `/etc`、网络、GRUB、内核或 systemd。

## 2. 质量门禁结果

| 命令 | 结果 |
|---|---|
| `make project-check` | PASS |
| `make doc-check` | PASS（README 本地链接有效；CI contract 字符串保留） |
| `make typecheck` | PASS（mypy strict，12 个源文件） |
| `make test` | **104 passed**（无 skipped；`lb` 已安装，集成测试实际执行） |
| `make build package-check` | PASS（wheel + sdist 构建并验证） |
| `ruff check src tests tools` | PASS |
| `ruff format --check` | PASS（32 个文件已格式化） |
| `make PYTHON=.venv/bin/python check` | PASS（`GATE_RC=0`，完整日志见 `build/test/reports/final-quality-gate.log`） |

首轮整改时为 101 passed、2 skipped（集成测试因缺 `lb` 按设计跳过，状态 SKIPPED 而非 PASS）；依赖安装后的最终门禁为 104 passed、0 skipped；
安装构建依赖并修复后，集成测试不再跳过，最终为 104 passed。

## 3. 本轮新增/扩展测试

| 文件 | 数量 | 覆盖 |
|---|---:|---|
| `tests/unit/test_boot_status.py` | 9 | 状态归一、记录解析、evaluate、退出码、日志扫描、`lxos-live login:` 真实主机名提示、证据 CLI |
| `tests/build/test_qemu_boot.py` | 7 | fake QEMU 全阶段 PASS、仅进程 NOT_VERIFIED、立即退出 FAIL、超时 TIMEOUT、输入缺失、阶段镜像 |
| `tests/unit/test_package_provenance.py` | 12 | verified/third_party/local/unknown/mixed/configured、签名失败、多架构、Deb822 |
| `tests/build/test_package_manifest.py` | +2 | 无证据 unknown、APT 下载证据 verified、兼容字段 |
| `tests/build/test_iso_validation.py` | 11 | xorriso 列表驱动、带引号真实输出、原始字符串不算证据、缺文件独立 FAIL、SquashFS、退出码 |
| `tests/build/test_live_build_config_check.py` | 5 | 静态/真实分离、BLOCKED、fake lb PASS、短路、参数错误 |
| `tests/unit/test_ci_stage_status.py` | 7 | stage 文件、状态映射、final_status、summary、CLI |
| `tests/build/test_ci_workflow.py` | 5 | 手动触发、权限、阶段、门控、QEMU 证据来源 |
| `tests/build/test_build_config.py` | 更新 | 断言静态检查新标记与 `console=ttyS0` 启动参数 |

现有测试未删除；`tests/build/test_iso_validation.py` 中被替换的是“以字节标记证明文件存在”的错误断言，
其验证入口、CLI 参数与测试文件名均保留，并扩展为 11 项真实结构检查逻辑测试。

## 4. 修复过程中的门禁问题

首轮整改发现并已修复：

- `Ruff E501`：`tests/build/test_iso_validation.py` 三处超长行 → 折行；
- `Ruff I001`：`tests/unit/test_boot_status.py` 导入顺序 → 调整；
- `ruff format --check`：4 个文件需格式化 → 执行 `make format`；
- 真实构建阶段 `lb` 递归执行 auto 脚本 → 全部 `lb` 调用加 `noauto`；
- 真实 `lb --version` 不存在 `lb version` 子命令 → 改用 `lb --version` / `dpkg-query`；
- 真实 OVMF 只有 `OVMF_CODE_4M.fd`/`OVMF_VARS_4M.fd` → QEMU 改用双 pflash drive；
- GRUB 缺字体 `/boot/grub/fonts/unicode.pf2` → 增加 `includes.binary` 字体文件；
- GRUB 菜单无超时且串口静默 → 新增 binary hook 设置 `set timeout=5` 与串口输出；
- `boot_status.py` 只识别 `lxos login:`，不识别真实 `lxos-live login:` → 正则修正并补单测；
- 最终门禁首次失败：新增 binary hook 缺少可执行位 → `chmod +x` 后通过。

## 5. 真实 ISO 专项命令结果

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `make iso-static-check` | 0 | PASS，明确 `static (no lb config executed)` |
| `make build-env-check` | 0 | PASS（安装完成后所有必需工具就绪） |
| `make iso-config-check` | 0 | PASS（真实 `lb config`，非静态替代） |
| `make build package-check` | 0 | PASS（Python 包门禁） |
| `make iso-build ISO_BUILD_ARGS="--with-sudo"` | 0 | PASS：真实 `lb build` 生成 ISO（首轮成功，后续补入确定性修复） |
| `./scripts/build/lxos-validate-iso --check-squashfs-superblock` | 0 | PASS：296 个 ISO 文件、SquashFS 4.0、`/etc/lxos-release`、981 个包 |
| `./scripts/test/lxos-test-iso --iso <canonical> --timeout 90` | 0 | PASS：UEFI/GRUB/Kernel/Live 五阶段全部真实证据 |

真实产物：

- ISO：`build/iso/lxos-0.2.0-dev-amd64.iso`
- 大小：`1137246208` bytes
- SHA256：`f8e9754d11c5bf4b6cf6c896f3c588c7d2162e78cc37021e07366c8d9ecd1752`
- 结构报告：`build/iso/validation-report.json`、`build/iso/final-validation.log`
- QEMU 报告：`build/iso/canonical-qemu/reports/qemu-iso.json`
- 串口证据：`build/iso/canonical-qemu/qemu/serial.log`

早期缺依赖预检报告 `build/test/reports/qemu-iso.json`、`build/test/reports/live-build-config.json`、
`build/test/reports/live-build-static-check.log`、`build/test/reports/live-build-config.log` 保留为历史证据，
记录的是 BLOCKED/FAIL 预检，不是启动成功证据。

## 6. 回归验证

已确认不受影响：

- 原有 Python 单元测试与 `tests/build/` 测试；
- Ruff lint / format、mypy strict；
- project-check、doc-check、wheel/sdist build、package-check；
- 基础 CI 工作流 `ci.yml` 的 doc_check contract 字符串；
- 原有 ISO 构建入口、manifest CLI 字段、七个 Makefile ISO 目标语义（其中 `iso-config-check` 升级为真实检查）。

## 7. 测试结论

代码级自动化测试全部通过（104 passed）；真实 ISO 结构验证与 QEMU/UEFI 五阶段启动均为 PASS。
仍保持 NOT VERIFIED 的项目：XFCE 桌面交互、中文输入法运行时、网络运行时、GitHub Actions 实际运行。
这些项目没有被记为 PASS，也不构成 ISO 发布授权。
