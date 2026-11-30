# LXOS-008 全量回归与质量门禁

## 真实命令与输出

* `./.venv/bin/python -m pytest -q` → **293 passed in 22.44s**。
* `./.venv/bin/python -m ruff check src tests tools` → **All checks passed!**
* `./.venv/bin/python -m ruff format --check src tests tools` → 全部文件已格式化。
* `./.venv/bin/python -m mypy` → **Success: no issues found in 21 source files**。
* `make check PYTHON=./.venv/bin/python` → 完成 wheel/sdist 构建，
  `tools/package_check.py dist` 输出 `Overall: PASS`（wheel 与 sdist 均 PASS）。
* `tools/doc_check.py` 与 `tools/project_check.py` 在合并门禁中通过。
* 工作流 YAML PyYAML 解析通过：`jobs = ['static-check', 'build-iso', 'release-gate']`。

## 测试增量

本轮新增/扩展的测试文件：

* `tests/unit/test_source_tree_identity.py`（18 用例）
* `tests/unit/test_build_execution_evidence.py`
* `tests/unit/test_reproducibility_check.py`
* `tests/unit/test_release_gate.py`（25 用例）
* `tests/unit/test_chinese_e2e_evidence.py`
* `tests/unit/test_runtime_failure_classification.py`（新增，5 用例）
* `tests/unit/test_ci_concurrency_recovery.py`（新增 9 用例，总计 25）

没有删除或降低任何既有测试；全部失败均通过修复代码实现，而非放宽断言。

结论：TEST_ACCEPTANCE **PASS**。
