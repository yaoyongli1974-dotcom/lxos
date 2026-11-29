# P2 全量回归与质量门禁

## 执行记录（2026-11-30，本地）

| 门禁 | 命令 | 结果 |
| --- | --- | --- |
| Lint | `./.venv/bin/python -m ruff check src tests tools` | PASS |
| Format | `./.venv/bin/python -m ruff format --check src tests tools` | PASS（45 files already formatted） |
| Typecheck | `./.venv/bin/python -m mypy` | PASS（18 source files） |
| 单元/集成测试 | `./.venv/bin/python -m pytest -q` | **164 passed in 16.50s**（基线 130 → +34） |
| 仓库健康 | `./.venv/bin/python tools/project_check.py` | Overall: PASS（报告 19 个未提交改动） |
| 文档一致性 | `./.venv/bin/python tools/doc_check.py` | Overall: PASS |
| 打包 | `./.venv/bin/python -m build --outdir dist` | wheel + sdist 构建成功 |
| 包元数据 | `./.venv/bin/python tools/package_check.py dist` | Overall: PASS |
| 组合门禁 | `make check PYTHON=./.venv/bin/python` | 全链 PASS |

新增/扩展测试文件：

* `tests/build/test_artifact_binding.py`（8 项，重写）
* `tests/unit/test_reproducibility_check.py`（8 项，重写）
* `tests/unit/test_apt_provenance_verify.py`（10 项，新增）
* `tests/unit/test_chinese_e2e_evidence.py`（7 项，新增）
* `tests/unit/test_network_resilience.py`（9 项，新增）
* 其余既有测试全部保留并通过，没有删除或降低任何断言。

## 真实运行时验证（非模拟）

* QEMU/UEFI 中文 E2E：已运行，整体 NOT VERIFIED（见 05 号报告）—— 这是诚实的“不可验证”，不是测试失败。
* QEMU/UEFI 运行时与网络恢复探测：已运行，见 06 号报告。
* GitHub Actions 真实云构建：未运行，NOT VERIFIED（见 03 号报告）。

## 变更留存

所有改动均保留在工作树，未执行 `git commit`、`git push`、`git tag` 或 release 操作。
