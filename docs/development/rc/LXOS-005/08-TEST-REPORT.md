# LXOS-005 测试报告

## 1. 质量门禁

最终 `make PYTHON=.venv/bin/python check` 在全部代码与文档修改后执行：`GATE_RC=0`，结果见
`build/test/reports/lxos005-final-quality-gate.log`。

门禁组成与结果：

| 检查 | 结果 |
|---|---|
| ruff check | PASS |
| ruff format --check | PASS |
| mypy strict | PASS（16 source files） |
| pytest | **130 passed** |
| project-check | PASS |
| doc-check | PASS |
| wheel + sdist build | PASS |
| package-check | PASS |

`make check` 仍保持 Python-only，不依赖 QEMU/live-build。

## 2. 新增测试

| 文件 | 覆盖 |
|---|---|
| `tests/unit/test_ci_stage_lifecycle.py` | CONDITIONAL 拒绝、生命周期字段与耗时、SKIP 原因、CI 身份、build_type、CLI 生命周期参数 |
| `tests/unit/test_reproducibility_check.py` | 字节可复现、不可复现、缺第二构建 NOT_VERIFIED、CLI verdict |
| `tests/unit/test_strong_build_info.py` | 强身份字段、本地标签、`SOURCE_DATE_EPOCH` |

上述 13 项定向测试全部通过；ruff/format/mypy 均通过。

## 3. 既有测试

保留了 LXOS-002–004 的全部测试（包括 bootstrap、QEMU 五阶段、ISO/xorriso/El Torito、S0–S4 provenance、CI stage、artifact binding）。没有用 Mock 替换真实集成测试；集成测试在缺少 `lb` 时使用显式 skip 而非伪造 PASS。

## 4. 真实命令证据

- `make iso-validate`：PASS（ISO 结构 + El Torito + 296 文件 + 981 包 + SquashFS）
- `make artifact-bind`：PASS（12 项绑定 + 5 个报告 SHA256）
- `qemu_runtime_probe.py`：5 项必需运行时证据 PASS（桌面、中文显示、中文输入环境、网络、服务）
- `chinese_e2e_probe.py`：真实端到端中文输入 **NOT VERIFIED**（见 06 报告）
- GitHub Actions：未执行，**NOT VERIFIED**

@1001@