# LXOS-003 CI 构建流水线验证报告

## 1. 范围与边界

本报告验证的是 CI 工作流是否具备“区分阶段成功与真实证据”的能力，以及本地语法/结构测试是否通过。
**未在 GitHub Actions 上实际运行工作流**，因此不能把 YAML 有效或 Job 成功写成构建成功。

## 2. 工作流整改

重写 `.github/workflows/iso-build.yml`，保留手动触发与安全边界：

- 触发：`workflow_dispatch` 仅手动触发；
- 权限：`permissions: contents: read`；
- 无自动 push / tag / release；
- 并发控制保持原有设置；
- 两个 Job：`static-check`（无需构建依赖）与 `build-iso`（依赖前者，`ubuntu-24.04`，超时 120 分钟）。

## 3. 阶段证据模型

新增 `tools/ci_stage_status.py`：每个阶段只有显式写入 `stage-<name>.json` 才可能记 PASS；
仅凭 Job outcome 成功一律映射为 `NOT_VERIFIED`，避免 YAML_VALID / JOB_STARTED 冒充 BUILD_PASS。

| 阶段 | 写入方式 | 本机状态 |
|---|---|---|
| `YAML_VALID` | Python `yaml.safe_load` 校验所有 workflow 后写 stage 文件 | 代码 PASS；Actions 未运行 |
| `static_config_check` | `make iso-static-check` | 本地 PASS；Actions 未运行 |
| `build_environment` | `make build-env-check`，记录 rc 与版本 | 安装依赖后本地 PASS；Actions 未运行 |
| `live_build_config_check` | `make iso-config-check` | 安装依赖后本地 PASS |
| `live_build_execution` | `make iso-build` | 本地首次构建成功；Actions 未运行 |
| `iso_artifact_validation` | `make iso-validate`，明确仅结构层 | 本地真实 ISO 结构验证 PASS；Actions 未运行 |
| `qemu_uefi_boot_test` | `make iso-test` 后读取 `qemu-iso.json` 的 `overall` 与 `checks.live_system` | 本地真实 QEMU 五阶段 PASS；Actions 未运行 |
| `live_system_boot_test` | 同上，读取 `checks.live_system` | 本地真实 Live 登录提示 PASS；Actions 未运行 |
| `artifact_integrity` | ISO、`.sha256`、build-info、manifest、报告齐全且 `sha256sum -c` 成功 | 本地产物齐全且校验 PASS；Actions 未运行 |

`Acceptance summary` 步骤使用 `if: always()` 运行 `ci_stage_status.py summary`，写入
`ci-acceptance-summary.json` 并追加 `$GITHUB_STEP_SUMMARY`。未提供 `--result` 时缺失证据映射为
NOT_VERIFIED，不会伪造 PASS。

## 4. 产物与资源管理

- 构建前记录 `df -B1 .` 与 `free -b`；安装依赖前不修改开发者宿主机；
- 依赖安装仅发生在 disposable runner：
  `live-build debootstrap xorriso squashfs-tools qemu-system-x86 ovmf`；
- 最终上传条件为 `iso-validation` 与 `artifact-integrity` 两步均成功；
- 产物名包含版本、amd64、短 Commit、UTC 日期与 run id；
- 失败时使用 `if: always()` 上传诊断日志，`if-no-files-found: ignore`；
- 中间静态证据单独上传，便于审计分层状态。

## 5. 本地验证命令与结果

```sh
python -c "import yaml, pathlib; [yaml.safe_load(p.read_text()) for p in pathlib.Path('.github/workflows').glob('*.yml')]"
.venv/bin/python -m pytest tests/unit/test_ci_stage_status.py tests/build/test_ci_workflow.py -q
```

结果：

```text
YAML syntax: OK
11 passed
```

`tests/build/test_ci_workflow.py`（5 项）断言：仅手动触发、最小权限、无 release 动作、九个阶段齐全、
最终上传受 validation + integrity 门控、静态 Job 无 `apt-get install`、QEMU 阶段读取
`qemu-iso.json` 的 `live_system` 记录（不以进程存在为依据）。
`tests/unit/test_ci_stage_status.py`（7 项）覆盖 stage round-trip、action result→状态、
final_status 优先级、summary/markdown、参数校验与 CLI 退出码。

## 6. 事实区分

| 表述 | 本轮真实状态 |
|---|---|
| `YAML_VALID` | 本地语法校验通过 |
| `JOB_STARTED` | NOT VERIFIED（已推送代码，但未触发 Actions） |
| `BUILD_PASS` | 本地 PASS；Actions NOT VERIFIED |
| `ISO_VALID` | 本地 PASS；Actions NOT VERIFIED |
| `QEMU_PASS` | 本地 PASS；Actions NOT VERIFIED |
| `LIVE_BOOT_PASS` | 本地 PASS；Actions NOT VERIFIED |
| `BLOCKED` | 初始缺依赖；安装后已解除 |
| `FAILED` | 初始预检按预期失败/BLOCKED；最终专项命令均 PASS |

## 7. 结论

CI 工作流代码与阶段证据能力已整改并通过本地结构测试（P1-05 的代码部分）。
本地真实构建、ISO 结构验证与 QEMU 五阶段启动均已 PASS；但 GitHub Actions 尚未实际运行，
因此不得据此宣布 CI 流水线成功。Actions 真实运行仍是 P1-05 的唯一剩余限制。
