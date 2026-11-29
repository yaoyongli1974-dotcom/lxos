# P1 工作流集成

## 实现（`.github/workflows/iso-build.yml`）

保持 `workflow_dispatch` 手动触发、`permissions: contents: read`、无 push/tag/release。

* 新增 `concurrency` 组 `iso-build-${{ github.ref }}`，`cancel-in-progress: false`，云端并发受控。
* `Set up Python` 后新增“Freeze source identity and initialise execution evidence”：冻结 trusted 身份到
  `build/iso/build-identity.json`，读取其中的 tree/config/commit/type，调用
  `build_execution_evidence.py init` 生成带 nonce 的 `build/iso/execution-evidence.json`。
* build-env 后新增“Capture typed build environment schema”：`build_environment.py capture` + `verify`。
* `Build ISO` 传入 `--identity build/iso/build-identity.json`，使 `lxos-build-iso` 复用而不重写已冻结身份
  （脚本新增 `--identity`，存在时先 verify --no-strict）；构建成功后 `finalize` + `verify` 执行证据，
  用真实日志/ISO/清单哈希绑定，expected commit 为 `${{ github.sha }}`。
* 上传产物追加 `execution-evidence.json`、`build-environment.json`、`reproducibility.json`。
* 新增 `release-gate` job：`needs: build-iso`、`if: always()`，`gh run download` 取回产物，运行
  `release_gate.py`，以 `continue-on-error` 呈现真实非 READY 结论并上传报告
  `lxos-release-gate-<run>-a<attempt>`。

`scripts/build/lxos-build-iso` 支持 `--identity PATH`，`.gitignore` 已忽略 `/build/*`，构建产物不会弄脏工作树。

## 验证

工作流用 PyYAML 解析成功，jobs = `static-check`、`build-iso`、`release-gate`；`test_ci_workflow.py` 通过。
真实云端执行：**NOT VERIFIED**（需要提交后由维护者手动触发，本轮禁止 push/release）。
