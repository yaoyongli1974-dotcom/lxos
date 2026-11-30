# LXOS-008 工作流集成

## 修改 `.github/workflows/iso-build.yml`

* 仍为 `workflow_dispatch` 手动触发，`permissions: contents: read`，
  `concurrency` 不取消进行中的构建；未添加任何 push/tag/release 步骤。
* 构建步骤在 `finalize` / `verify` 执行证据时支持可选 `LXOS_ATTESTATION_KEY` secret：
  仅当 secret 存在才写入受保护临时文件并传入 `--attestation-key`；缺失时保持
  `INDEPENDENCE_NOT_VERIFIED`，不会伪造信任根。
* 新增崩溃恢复步骤：执行 `ci_stage_status.py recover` 与 `verify-evidence`，输出上报。
* 新增诚实独立构建结论步骤：在没有第二个独立 runner/attestation 的本次运行中，
  写入 `build/release/reproducibility.json`，`verdict=NOT_VERIFIED`，并携带真实冻结身份字段与
  可复现 `report_sha256`，避免 Release Gate 误判。
* 上传清单新增 `ci-recovery-report.json` 与 `ci-evidence-verification.json`；原有 ISO、
  build-info、manifest、binding、APT、runtime、状态报告、Release Gate 报告等上传保持不变。
* `release-gate` 作业仍为 `needs: build-iso`，下载构建产物后运行统一 Release Gate；
  非 READY 只记录警告，不触发发布。

## 验证

用 PyYAML 解析：`jobs = ['static-check', 'build-iso', 'release-gate']`，
`build-iso` 共 23 个步骤；YAML 解析通过。未进行真实云端 workflow run，
因此云端执行结果 NOT VERIFIED。

结论：工作流代码集成 **PASS**；真实云端执行 **NOT VERIFIED**。
