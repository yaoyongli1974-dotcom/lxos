# LXOS-006 修改报告

所有改动均位于工作树（未提交、未推送、未打标签）。基线 HEAD：`5a16c5e8133ce029c44f92e30e5348e3fca257ff`。

## 新增文件

| 路径 | 用途 |
| --- | --- |
| `tools/build_identity.py` | 构建前冻结提交/脏状态/树哈希/配置哈希/时间基准/CI 身份，构建后复验；fail-closed。 |
| `tools/apt_provenance_verify.py` | 只读 APT S0-S4 证据完整性审计，永不升级等级。 |
| `tests/unit/test_apt_provenance_verify.py` | 10 项审计器测试。 |
| `tests/unit/test_chinese_e2e_evidence.py` | 7 项中文 IME 证据模型测试（含反伪 PASS 用例）。 |
| `tests/unit/test_network_resilience.py` | 9 项断网/恢复/失败分类测试（含终端噪声鲁棒性用例）。 |
| `docs/development/rc/LXOS-006/00..11` | 本轮 12 份技术报告。 |

## 修改文件

| 路径 | 修改摘要 |
| --- | --- |
| `tools/artifact_binding.py` | 由 12 项弱检查重写为 40+ 项 fail-closed 强绑定；结构化 `check_id/expected/actual/evidence/error`；身份、清单哈希、CI 元数据、报告交叉校验；schema v2。 |
| `tools/build_info.py` | `strong_build_info_document()` 支持冻结 `identity=`；禁止构建后实时读取 commit/dirty；新增身份/时间基准/CI 字段。 |
| `tools/package_manifest.py` | `write_manifest()` 支持 `identity=`，写入 build id、source commit/dirty、哈希字段与 schema v1。 |
| `tools/ci_stage_status.py` | 引入 PENDING/RUNNING 与合法迁移、尝试号/重试、状态文件完整性、fsync 原子写、start/pass/fail/skip/block/retry/state-report CLI。 |
| `tools/reproducibility_check.py` | 14 项必填字段输入验证、环境与密钥文件比对、清单哈希重算、严格结论判定。 |
| `tools/chinese_e2e_probe.py` | 移除 shell `echo` 造文件伪 PASS；13 项证据模型；真实焦点/IME/OCR/保存重开流程；OCR 不可用即 NOT VERIFIED。 |
| `tools/qemu_runtime_probe.py` | 断网期 DOWN* 与恢复期 RE* 独立标记；网络三项进入 REQUIRED；失败分类诊断；修正终端噪声/命令回显导致的诊断矛盾。 |
| `scripts/build/lxos-build-iso` | 构建前冻结身份；唯一 build id；改用构建标记选取 ISO（排除旧 ISO）；先清单后 build-info；构建后身份复验。 |
| `scripts/build/lxos-generate-build-info` | `--identity`，提交/build id/时间均取冻结值。 |
| `scripts/build/lxos-generate-manifest` | `--identity` 透传。 |
| `.github/workflows/iso-build.yml` | 真实 CI 状态机迁移；唯一 build id；APT 审计/状态完整性/CI 元数据步骤；强绑定参数；扩充上传产物；无 push/tag/release。 |
| `Makefile` | 新增 identity-freeze / identity-verify / ci-stage / apt-provenance-verify / chinese-e2e 目标与帮助文本。 |
| `tests/build/test_artifact_binding.py` | 重写 fixture 为真实 git 仓库 + 完整身份/报告；8 项强绑定测试。 |
| `tests/unit/test_reproducibility_check.py` | 重写为完整身份字段与唯一 build id；8 项严格判定测试。 |

## 没有做的事

* 没有 `git commit` / `git push` / `git tag` / release 操作。
* 没有伪造云端 run id、ISO 构建时间、中文候选窗 OCR 结果或第二次可复现构建。
* 没有删除或弱化既有测试；基线 130 项测试全部保留并通过。
