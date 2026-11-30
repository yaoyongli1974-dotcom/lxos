# LXOS-014 最终验收报告

## 1. 基线与交付

* 任务基线（任务书）：`b09d88f981a53f5c5231e5bb510f21bcade74e7c`（已过期）。
* 真实基线 HEAD：`c09b876bacd070537c81e04ad91573c2841f2a60`（LXOS-013 云端 workflow 修复）。
* 分支：`fix/lxos-014-environment-key-zero-access`（从真实基线创建，未覆盖后续提交）。
* 本轮只处理四项遗留问题：密钥零访问、GitHub API 最小权限、修复后云端 Path A/B、最终 ISO SHA256。未重复开发 ISO 命名、Artifact Manifest、Release Gate 核心或 Secret Scanner。

## 2. 修改文件与关键函数

* `.github/workflows/iso-build.yml`
  * `path-probe`、`release-gate`、带密钥的 `release-secret-scan` 均要求 `success() && steps.env-protection.outcome == 'success'`。
  * 新增失败路径 `release-secret-scan-no-key`（`failure() && steps.env-protection.outcome != 'success'`），不注入验证密钥、不使用 `--secret-env`，输出中性报告 `upload-scan-release-no-key.json`。
  * 上传 release 报告接受任一扫描报告；最终 ISO 上传仍要求带密钥扫描成功及所有门禁成功。
  * 新增 `Download final artifact and verify SHA256`：下载 `needs.build-iso.outputs.final_artifact`，重算权威 ISO SHA256，与源 ISO、`.sha256` sidecar、`build/release/artifact-index.json` 比对，写入 `build/release/final-artifact-sha256.json`，不一致即非零失败。
* `tests/build/test_ci_workflow.py`：新增 6 项零访问/失败扫描/最终 SHA256 测试，共 33 项通过。
* `tools/environment_protection_verify.py`
  * 新增脱敏 `api_permission_source`（`DEDICATED_READ_CREDENTIAL` / `DEFAULT_GITHUB_TOKEN`），优先使用 `GH_ENV_READ_TOKEN`。
  * 新增顶层 `api_status`：`ok/401/403/404/timeout/malformed/unavailable`，纳入报告规范化哈希。
  * 所有 API 错误状态均 NOT VERIFIED；403 既不 PASS 也不 FAIL；不记录 token 值、reviewer 身份或分支模式原文。
* `tests/unit/test_environment_protection_verify.py`：新增 224 行测试，保留全部原测试；定向 68 项通过。

## 3. 真实验证与质量门禁

* `pytest -q` -> **523 passed**
* `ruff check src tests tools` -> All checks passed
* `ruff format --check src tests tools` -> 63 files already formatted
* `mypy` -> Success, 25 source files
* `tools/doc_check.py` -> Overall PASS
* `tools/project_check.py` -> Overall PASS
* 工作流 YAML 解析通过；Python 嵌入片段编译通过；无 `continue-on-error`、无 `|| true`。

## 4. GitHub Environment API 与保护摘要

真实 API 读取 `lxos-release-gate` 成功；当前配置含 `branch_policy`、`required_reviewers`、`wait_timer`，部署分支策略为自定义策略。之前 Wait timer 为 60 分钟导致旧 run 阻塞，现已调为 0。`Prevent self-review` 已按用户截图处于未勾选状态。

`GH_ENV_READ_TOKEN` 专用最小读凭证尚未配置，因此 `api_permission_source` 实际操作为 `DEFAULT_GITHUB_TOKEN`。代码已支持专用读凭证，但平台侧未落地，故 API 最小权限闭环为 CONDITIONAL PASS。

## 5. 密钥边界

已审计 workflow/tool/tests 中所有 `LXOS_ATTESTATION_VERIFY_KEY` 引用。失败路径无密钥注入；所有注入密钥的步骤均显式要求环境保护验证成功；没有通过 job outputs、artifacts、cache、日志或命令行参数传递密钥；密钥暂存于 `$RUNNER_TEMP`，`umask` / `trap` / `chmod 600` 齐备。

代码层面 ZERO_ACCESS_CODE_ACCEPTANCE 为 PASS；真实云端失败路径零访问仍待修复后真实 run 证明。

## 6. 云端 Path A/B 与最终 SHA256 证据

旧 run `46375671055`（commit `b09d88f`，修复前）静态检查通过，但 build-iso 在 `Resolve authoritative ISO name and path` 因 `ModuleNotFoundError: No module named 'lxos_meta'` 失败。根因是 workflow 的 Python one-liner 缺少 `PYTHONPATH=tools`，已在 LXOS-013 修复并提交 `c09b876`。本轮的零访问/最终 SHA256 代码尚未在真实云端 run 中执行。

* 真实 Path A 证据（RELEASE_BLOCKED、非零、无最终 ISO 上传、失败路径无密钥）：**NOT VERIFIED**。
* 真实 Path B 证据（RELEASE_READY、最终 ISO 上传、独立下载与 SHA256 一致）：**NOT VERIFIED**。
* 最终 Artifact ID、下载结果、SHA256 一致性报告：**NOT VERIFIED**。

需要在 `fix/lxos-014-environment-key-zero-access` 分支手动触发一次新的 ISO Build workflow，并上报新 Run ID/Attempt，才能采集上述证据。

## 6b. 真实云端 run 46398471136 失败与修复

用户手动触发的新 run `46398471136`（workflow_dispatch，commit `c0328124`，created `2026-11-30T10:16:38Z`）整体 FAILURE。static-check SUCCESS，其中密钥扫描通过（目录误报修复生效）；build-iso 在 `Build ISO` 步骤失败。

真实根因：

1. live-build `3.0~a57-1`（ubuntu-24.04 runner）不支持 `config/live-build/auto/config` 中五个 flag：`--chroot-squashfs-compression-type=zstd`、`--bootloaders=syslinux grub-efi`、`--uefi-secure-boot=disable`、`--updates=true`、`--image-name=lxos`。本地 `/usr/bin/lb config --help` 支持这五个 flag，因此之前本地测试未暴露。
2. 多个 `ci_stage_status.py` 调用把两个证据路径写在同一个 `--evidence` 后面，runner 报 `unrecognized arguments`，掩盖了真实构建失败。

已修复（本地，待云端复验）：

* `config/live-build/auto/config` 新增 `lb_supports_option()`，仅当当前 `lb config --help` 支持时才追加上述五个 flag；`bash -n` 通过。
* `.github/workflows/iso-build.yml` 把所有多路径 `--evidence` 改为可重复的 `--evidence PATH`；YAML 解析通过。
* 新增回归测试 `tests/build/test_build_config.py::test_unsupported_live_build_flags_are_conditional` 与 `tests/build/test_ci_workflow.py::test_no_bare_multi_path_evidence_arguments`；定向测试 40 passed。

该 run 仍使用修复前代码，不能作为 Path A/B 通过证据。Path A/B 与最终 SHA256 继续保持 NOT VERIFIED，需在修复推送后重新手动触发。

## 7. 最终状态

| 项目 | 状态 |
| --- | --- |
| CODE_ACCEPTANCE | PASS |
| ZERO_ACCESS_CODE_ACCEPTANCE | PASS |
| API_PERMISSION_ACCEPTANCE | CONDITIONAL PASS |
| CLOUD_PATH_A | NOT VERIFIED |
| CLOUD_PATH_B | NOT VERIFIED |
| FINAL_ISO_SHA256_CONSISTENCY | NOT VERIFIED |
| OVERALL_RESULT | CONDITIONAL PASS |

## 8. 发布建议与待办

不建议合并或发布。待完成：

1. 在分支 `fix/lxos-014-environment-key-zero-access` 手动触发一次全新 ISO Build workflow。
2. 采集 Path A blocking 证据、Path B success 证据、unified gate report、最终 artifact ID 与下载后 SHA256。
3. 如需 API 最小权限闭环 PASS，配置只读环境配置凭证 `GH_ENV_READ_TOKEN` 并复验。
4. 用户此前在聊天中明文提供过 GitHub token，必须轮换/撤销；本报告和任何提交均不包含 token 或 secret 值。

## 6c 云端 run #4/#5 失败与修复

真实云端 run `46405463498`（#4，commit `4ee1a46`）与 `46406542927`（#5，同 commit）均在 build-iso 的 `Build ISO` 步骤失败，未产生 Path A/B 证据。

* #3 `46398471136`（commit `c0328124`）根因：live-build `3.0~a57-1` 不接受五个较新 `lb config` 参数；同时多处 `--evidence` 后跟裸位置参数导致 `unrecognized arguments`。修复：`config/live-build/auto/config` 增加 `lb_supports_option()`，仅在本地 `lb config --help` 支持时追加这些参数；workflow 全部 `--evidence` 改为可重复单路径。
* #4/#5 根因：身份冻结发生在 `Real live-build configuration check` 之前，该检查会生成 `config/includes.chroot/etc/lxos/*` 等构建输入，导致 `identity_build_config_hash`、`identity_input_manifest_hash` 与计数在 `lxos-build-iso --identity` 复核时 FAIL。修复：将 `Freeze source identity and initialise execution evidence` 与 `Capture typed build environment schema` 移到 `Real live-build configuration check` 之后、`Build ISO` 之前，不降低任何身份校验。
* 新增回归测试：`test_unsupported_live_build_flags_are_conditional`、`test_no_bare_multi_path_evidence_arguments`、`test_identity_freeze_follows_live_config_generation`。
* 本地门禁：pytest 526 passed，ruff/format/mypy(25)/doc/project PASS。

CLOUD_PATH_A / CLOUD_PATH_B / FINAL_ISO_SHA256_CONSISTENCY 仍为 NOT VERIFIED，等待修复后新云端 run。

## 6d. 云端 run #6 失败与最终证据参数修复

真实云端 run `46409895417`（manual workflow_dispatch，commit `ff43a7d4d3d400ad6a970e5140f2b7570a09b95b`，created 2026-11-30T11:30:05Z）整体 FAILURE：

* static-check job `141817792173` SUCCESS（含 secret scan 与上传）。
* build-iso job `141818725809` 在 `Build ISO` 步骤 FAILURE；前置的 identity freeze、live-build config check 均 SUCCESS，说明身份冻结顺序修复生效。
* 剩余根因：`ci_stage_status.py` 的 `--evidence` 仍有裸位置参数（`ci-live-build-config.log`、`build-identity.json`、`execution-evidence.json`），产生 `unrecognized arguments`；级联 manifest 缺失。

已在工作树将三处裸路径全部改为可重复的 `--evidence PATH`（替换计数 2/1/2），YAML 解析通过。全量门禁：pytest 526 passed，ruff/format/mypy(25) PASS。云端 Path A/B 与最终 ISO SHA256 仍未验证；必须在新 commit 上重新手动触发云端 run。

### 6e. Real cloud run #7 and remaining fixes

Real cloud run `46412803905` (manual `workflow_dispatch`, head `8e5687491a7f3a97015bbd4ad20206c42d472d06`) reached `live_build_config_check: PASS` and `Freeze source identity...` SUCCESS, confirming the earlier conditional live-build flags, repeatable `--evidence` flags, and identity-freeze reordering worked. `Build ISO` then failed with `E: Unable to locate package linux-amd64` from `lb_chroot_linux-image`: live-build `3.0~a57-1` defaults `LB_LINUX_PACKAGES` to `linux`, which with flavour `amd64` produces the invalid package `linux-amd64`. The workflow also tried to transition `build_execution_verification` without first calling `ci_stage_status.py start`, producing `ERROR: no state file for stage build_execution_verification; call 'start' first`.

Fixes applied locally and covered by regression tests:
- `config/live-build/auto/config` now appends `--linux-packages=linux-image` when the installed `lb config --help` supports that flag, so cloud live-build installs `linux-image-amd64` instead of `linux-amd64`. Local live-build keeps equivalent behavior.
- `.github/workflows/iso-build.yml` now calls `ci_stage_status.py start --stage build_execution_verification` before the corresponding `stage`/`pass|fail` transitions, preserving the real lifecycle and blocking semantics.
- Added `tests/build/test_build_config.py::test_linux_packages_flag_is_explicit_and_conditional` and `tests/build/test_ci_workflow.py::test_build_execution_verification_lifecycle_is_started`.

Full gates after these fixes: `pytest -q` 528 passed, ruff check/format clean, mypy Success (25 files), doc-check PASS, project-check PASS. Real cloud Path A/B and final ISO SHA256 remain NOT VERIFIED until a fresh run on the new commit is completed.


### 6e 云端 run #8 的失败与修复（真实证据）

Run ID `46416495144`（workflow_dispatch，attempt 1，commit `bbf34a748b765aeacb951705dcc20e166dfb8c81`，created 2026-11-30T12:13:11Z）整体 FAILURE。static-check SUCCESS；build-iso job `141840568340` 在步骤 1–11（含 `Real live-build configuration check`、`Freeze source identity`、`Capture typed build environment schema`）全部 SUCCESS 后，`Build ISO` 失败。任务日志显示根因：`E: debian-installer flavour none not supported.`，即云端 live-build `3.0~a57-1` 不接受 `--debian-installer=none`，而本地新版 live-build 接受。

修复：`config/live-build/auto/config` 将 `--debian-installer` 改为条件式——仅当 `lb config --help` 声明支持 `none` 时追加 `--debian-installer=${DEBIAN_INSTALLER}`，否则追加 `--debian-installer=false`，不降低安装门禁。新增 `tests/build/test_build_config.py::test_debian_installer_flavour_has_compatible_fallback`。全量门禁：pytest 529 passed，ruff check PASS，mypy 25 files PASS，doc-check/project-check PASS。

云端 Path A / Path B / 最终 Artifact SHA256 仍为 NOT VERIFIED，等待在修复后的新提交上重新手动触发。

### 6f 云端 run #9 的失败与修复（真实证据）

Run ID `46420406109`（workflow_dispatch，attempt 1，commit `145592fc591e9fc786c44531f4f7ed698f86f3f2`，created 2026-11-30T12:37:22Z）整体 FAILURE。static-check SUCCESS；build-iso job `141853964979` 在步骤 1–11（含 `Real live-build configuration check`、`Freeze source identity`、`Capture typed build environment schema`、`build_execution_verification` 正确 start/PASS）全部 SUCCESS 后，`Build ISO` 失败。任务日志显示根因：`E: Unable to locate package syslinux-themes-ubuntu-oneiric` 与 `E: Unable to locate package gfxboot-theme-ubuntu`，即云端 live-build `3.0~a57-1` 在 Ubuntu runner 上以默认 ubuntu mode 注入 Ubuntu 专用主题包，而本构建应为 Debian trixie。

修复：`config/live-build/auto/config` 增加锁定 `MODE="debian"`，并在 `lb_supports_option "--mode"` 时显式追加 `--mode=${MODE}`，不降低任何构建或验证门禁。新增 `tests/build/test_build_config.py::test_debian_mode_is_locked_and_explicit`。全量门禁：pytest 530 passed，ruff check/format PASS，mypy Success (25 files)，doc-check PASS，project-check PASS。

云端 Path A / Path B / 最终 Artifact SHA256 仍为 NOT VERIFIED，等待在修复后的新提交上重新手动触发。

### 6g 云端 run #10 的失败与修复（真实证据）

Run ID `46432218107`（workflow_dispatch，attempt 1，commit `5b896113f2b1fb48ab8d638f20afb229e6b45b49`，created 2026-11-30T13:48:50Z）整体 FAILURE。static-check SUCCESS；build-iso job `141894864092` 在步骤 1–11（含 `Real live-build configuration check`、`Freeze source identity`、`Capture typed build environment schema`、`build_execution_verification` 正确 start/PASS）全部 SUCCESS 后，`Build ISO` 失败。任务日志显示根因：`E: The repository 'http://security.debian.org/debian-security trixie/updates Release' does not have a Release file.`，即云端旧版 live-build `3.0~a57-1` 为 Debian trixie 生成了错误的 security suite `trixie/updates`，而正确 suite 应为 `trixie-security`。

修复：`config/live-build/auto/config` 改用 `--security=false` 关闭旧版 live-build 的错误默认 security 行；新增 `config/live-build/config/archives/lxos-security.list.chroot`，显式写入 `deb http://security.debian.org/debian-security @DISTRIBUTION@-security @ARCHIVE_AREAS@`（及 deb-src），在任何 live-build 版本下都使用正确的 `trixie-security` suite，不降低安全更新门禁。新增 `tests/build/test_build_config.py::test_security_suite_uses_explicit_debian_security_list`，断言 `--security=false`、禁用 `--security=true`、自定义 security list 使用 `@DISTRIBUTION@-security` 且无 `trixie/updates`。全量门禁：pytest 531 passed，ruff check/format PASS，mypy Success (25 files)，doc-check PASS，project-check PASS。

云端 Path A / Path B / 最终 Artifact SHA256 仍为 NOT VERIFIED，等待在修复后的新提交上重新手动触发。

### 6h 云端 run #11 的失败与修复（真实证据）

Run ID `46451925160`（workflow_dispatch，attempt 1，commit `bc4d0851f10971fd75a4c406186b20d37cf964a8`，created 2026-11-30T15:34:43Z）整体 FAILURE。static-check SUCCESS；build-iso job `141964815442` 在步骤 1–11（含 `Real live-build configuration check`、`Freeze source identity`、`Capture typed build environment schema`、`build_execution_verification` 正确 start/PASS）全部 SUCCESS 后，`Build ISO` 失败。任务日志显示根因：`cp: cannot stat '/root/isolinux/isolinux.bin'` 与 `cp: cannot stat '/root/isolinux/vesamenu.c32'`，即云端 runner 缺少 isolinux 引导包，live-build 的 bootloader symlink 悬空，`/root/isolinux` 未填充。

排查确认：Debian trixie 的 `syslinux` 包不含 `isolinux.bin`；`syslinux-common` 含 `vesamenu.c32` 等 c32 模块但不含 `isolinux.bin`；`isolinux.bin` 由独立 `isolinux` 包提供。修复：在 `.github/workflows/iso-build.yml` 的构建依赖 apt 安装列表中追加 `isolinux syslinux-common syslinux`，保证 bootloader 文件真实存在，不降低任何构建或验证门禁。新增 `tests/build/test_ci_workflow.py::test_build_image_bootloader_packages_are_installed`。

全量门禁：pytest 532 passed，ruff check/format PASS，mypy Success (25 files)，doc-check PASS，project-check PASS。

云端 Path A / Path B / 最终 Artifact SHA256 仍为 NOT VERIFIED，等待在修复后的新提交上重新手动触发。


### 6i 云端 run #12 的失败与修复（真实证据）

Run ID `46455352057`（workflow_dispatch，attempt 1，commit `2a9a677b9ca693a7d32c0df4adde472fd05f9706`，created 2026-11-30T15:52:40Z）整体 FAILURE。static-check `141976728432` SUCCESS；build-iso job `141976895087` FAILED；release-gate `141980904604` FAILED as dependent。与 run #11 相同，`Build ISO` 阶段失败于 `cp: cannot stat '/root/isolinux/isolinux.bin'` 与 `cp: cannot stat '/root/isolinux/vesamenu.c32'`，随后 `make: *** [Makefile:96: iso-build] Error 1`。此前所有前置阶段（含 `live_build_config_check`、`Freeze source identity`、`Capture typed build environment schema`、`build_execution_verification` start/PASS）均为 SUCCESS。根因进一步确认：`isolinux` / `syslinux-common` 仅装到宿主 runner 不足以解析 live-build bootloader 的 chroot 内符号链接目标；必须在 chroot 包列表中安装提供 `/usr/lib/ISOLINUX/isolinux.bin` 的 `isolinux` 包。

修复：将 `isolinux` 追加到**已跟踪**的 `config/live-build/config/package-lists/lxos-base.list.chroot`，使 chroot 内存在 bootloader 符号链接目标，不降低任何门禁。此前误改的 `live.list.chroot` 被 `.gitignore` 忽略、未被 git 跟踪，因此不会进入云端；已更正。新增 `tests/build/test_build_config.py::test_isolinux_bootloader_is_in_tracked_chroot_package_list`，断言该已跟踪列表显式包含 `isolinux`。全量门禁：pytest 533 passed，ruff check/format PASS，mypy Success (25 files)，doc-check PASS，project-check PASS。

云端 Path A / Path B / 最终 Artifact SHA256 仍为 NOT VERIFIED，等待在修复后的新提交上重新手动触发。
