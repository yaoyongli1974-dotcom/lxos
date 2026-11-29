# P2 全量回归

## 门禁结果（本地，2026-11-30）

| 门禁 | 命令 | 结果 |
| --- | --- | --- |
| Lint | `./.venv/bin/python -m ruff check src tests tools` | PASS |
| Format | `./.venv/bin/python -m ruff format --check src tests tools` | PASS（53 files） |
| Typecheck | `./.venv/bin/python -m mypy` | PASS（21 source files） |
| 测试 | `./.venv/bin/python -m pytest -q` | **221 passed in 19.60s**（基线 164 → +57） |
| 文档一致性 | `./.venv/bin/python tools/doc_check.py` | Overall: PASS |
| 仓库健康 | `./.venv/bin/python tools/project_check.py` | Overall: PASS |

## 新增/重写测试

* `tests/unit/test_reproducibility_check.py` — 18 项（重写，严格判定矩阵）。
* `tests/unit/test_build_execution_evidence.py` — 10 项（新增）。
* `tests/unit/test_source_tree_identity.py` — 10 项（新增）。
* `tests/unit/test_build_environment.py` — 8 项（新增）。
* `tests/unit/test_ci_concurrency_recovery.py` — 9 项（新增）。
* `tests/unit/test_release_gate.py` — 9 项（新增）。

既有测试全部保留并通过；没有删除或降低任何断言。

## 限制

221 项都是自动化/单元与静态检查，不能替代真实云端构建、独立第二次构建或真实 IME OCR 证据。
工作树改动未提交、未推送、未打标签。
