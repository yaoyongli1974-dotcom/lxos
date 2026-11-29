# LXOS-003 Live Build 配置分层验证报告

## 1. 问题与整改目标

基线中 `config/live-build/auto/config --check` 只做静态检查，但 Makefile 的 `iso-config-check`
和文档表述容易让人误以为“真实 `lb config` 已成功”。本轮把静态检查与真实 Live Build 配置检查分离。

## 2. 分层模型

| 层 | 名称 | 含义 | 最终结果 |
|---|---|---|---|
| 1 | `static_config_check` | 参数、目录、包清单、Hook 路径、环境变量等静态检查 | PASS |
| 2 | `live_build_config_check` | 实际执行 `lb config`，记录版本、返回码、目录证据 | PASS |
| 3 | `live_build_execution` | 实际 `lb build` 生成 ISO | PASS（首次构建成功；后续第二轮重建被工具超时中断，未覆盖最终产物） |
| 4 | `iso_artifact_validation` | 真实 ISO 结构验证 | PASS |
| 5 | `qemu_uefi_boot_test` | 真实固件/内核阶段验证 | PASS |
| 6 | `live_system_boot_test` | 真实 Live 系统启动验证 | PASS |

上层 PASS 不代表下层 PASS；本表逐层列出独立证据。

## 3. 静态检查

命令：

```sh
make iso-static-check
```

真实输出摘要：

```text
Check level:       static (no lb config executed)
Static config check: PASS
live_build_config = NOT VERIFIED (lb config was not executed)
Config check: PASS
```

`Config check: PASS` 作为兼容旧调用的别名保留；新增字段明确检查级别。
`auto/config --check` 不调用 `lb`，不生成构建目录，不证明真实配置成功。

## 4. 真实配置检查

新增 `scripts/build/lxos-check-live-build-config`：

- 先运行静态检查；静态失败则短路，退出 1；
- 静态通过后调用 `config/live-build/auto/config` 执行真实 `lb config`；
- 支持 `--report-dir DIR`；
- 默认写入 `build/test/reports/`：
  - `live-build-static-check.log`
  - `live-build-config.log`
  - `live-build-config.json`
- JSON 字段：`static_config_check`、`live_build_config_check`、`live_build_execution`、
  `iso_artifact_validation`、`overall`、`exit_code`、`lb_version`、`evidence_method`、`logs`、`timestamp_utc`；
- 退出码：0 两层均 PASS；1 FAIL；2 BLOCKED（缺 lb）；4 参数无效；
- 测试钩子 `LXOS_TEST_FORCE_LB_MISSING=1` 可在有 lb 的环境中确定性地验证 BLOCKED 路径。

初始缺依赖执行：

```sh
make iso-config-check
```

结果：

```text
live_build_config_check = BLOCKED (lb not installed; static PASS is not a real config check)
make: Error 2
```

安装 `live-build` 等依赖并修复 `lb` 递归调用（`lb config noauto`）后重新执行，结果：

```text
live_build_config_check: PASS
```

日志：`build/test/reports/live-build-config.log`、`build/test/reports/live-build-static-check.log`；
JSON：`build/test/reports/live-build-config.json`。

## 5. Makefile 与文档

- 新增 `make iso-static-check`，含义为“不依赖 lb 的静态检查”；
- `make iso-config-check` 改为真实 Live Build 配置检查；
- `make check` 保持 Python 快速质量门禁，不触发 ISO 构建；
- `.github/workflows/ci.yml` 基础门禁改用 `make iso-static-check`；
- `.github/workflows/iso-build.yml` 先跑静态检查，安装依赖后再跑真实配置检查；
- 文档 `config/live-build/README.md`、`docs/development/LXOS-002-BUILD-GUIDE.md`、
  `docs/architecture/LXOS_LIVE_BUILD_ARCHITECTURE.md`、`README.md` 均更新为分层表述。

## 6. 自动化测试

新增 `tests/build/test_live_build_config_check.py`（5 项）：缺 lb BLOCKED、fake lb 真实 PASS、
静态失败短路、无效参数退出 4、Makefile 目标映射。更新 `tests/build/test_build_config.py` 断言静态标记。
执行结果：相关 10 项测试通过；`bash -n` 对所有脚本与 Hook 通过。

## 7. 结论

| 验收项 | 判定 |
|---|---|
| P1-03 静态与真实配置分离 | PASS |
| P1-04 真实 `lb config` 执行并有日志 | PASS（安装依赖后） |
| 静态 PASS 不误报真实配置 PASS | PASS |
| 普通 `make check` 不被 ISO 构建拖慢 | PASS |

真实配置、真实构建、结构验证与启动验证均已取得独立证据；剩余限制见
[09-RELEASE-READINESS.md](./09-RELEASE-READINESS.md)。
