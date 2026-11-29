# 06 — LXOS-004 测试报告

## 质量门禁

`make PYTHON=.venv/bin/python check` → `GATE_RC=0`：

| 检查 | 结果 |
|---|---|
| `ruff check` | PASS |
| `ruff format --check` | PASS |
| `mypy strict` | PASS（14 源文件） |
| `pytest` | **117 passed** |
| `project-check` | PASS |
| `doc-check` | PASS |
| wheel + sdist + `package-check` | PASS |

日志：`build/test/reports/lxos004-quality-gate-prelim.log`。

## 新增/扩展测试

- `tests/unit/test_package_provenance.py`：S0–S4、架构冲突、签名失败、`signed-by` 单独不成立、哈希不匹配；
- `tests/build/test_package_manifest.py`：新 evidence 参数与 summary 键；
- `tests/build/test_iso_validation.py`：`-report_el_torito` fake 结果与四项 El Torito 决定性检查；
- `tests/unit/test_ci_stage_status.py`：畸形 JSON、commit mismatch、非 PASS 退出码；
- `tests/build/test_ci_workflow.py`：12 stage、门控、保留期、`lb --version`、runtime 接线；
- `tests/build/test_artifact_binding.py`：PASS、commit 不符、哈希篡改、缺报告、报告哈希映射。

## 真实命令结果

| 命令 | 结果 |
|---|---|
| `lxos-validate-iso` | PASS（296 文件、El Torito 四项 PASS、981 包） |
| `lxos-test-iso` | PASS（QEMU 五阶段） |
| `qemu_runtime_probe.py` | PASS（桌面/中文/网络/服务五项） |
| `artifact_binding.py` | PASS（ISO/报告/commit 关联） |

## 修复清单

- provenance 去掉“官方域名即 verified”的伪证明；
- El Torito 与文件存在分离，去掉 EFI 双检复用同一文件；
- `lb version` → `lb --version`；
- 报告 commit / 测试数 / GRUB banner / uncommitted 描述一致性；
- QEMU runtime 探针的 ANSI、服务探测、VNC 渲染与截图采样；
- 畸形 stage JSON 与 commit 不一致不再静默通过。

## 历史对照

LXOS-003 最终为 104 passed；本轮新增 13 个测试后为 117 passed。早期 101 passed / 2 skipped 为历史中间状态，仅作审计记录。
