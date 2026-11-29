# LXOS-006 基线审计 (P0)

审计日期：2026-11-30。范围：`/home/yao/lxos`，分支 `main`，HEAD `5a16c5e8133ce029c44f92e30e5348e3fca257ff`。

## 环境事实

| 项 | 结果 |
| --- | --- |
| 工作树（开始时） | 干净，`git diff --stat` 为空 |
| 远端 | `git@github.com:yaoyongli1974-dotcom/lxos.git` |
| GitHub Actions 环境变量 | 无（本地会话），`gh` 与 token 存在但未用于推送 |
| Python/pytest | `./.venv/bin/python` 3.13.5 / pytest 9.2.0（系统 python3 无 pytest） |
| QEMU / OVMF | `qemu-system-x86_64` 可用；`/usr/share/OVMF/OVMF_CODE_4M.fd` 与 `OVMF_VARS_4M.fd` 实际存在（可运行真实 QEMU/UEFI 探测） |
| `SOURCE_DATE_EPOCH` | 未设置 |
| tesseract / chi_sim | 不存在（中文候选窗 OCR 不可验证） |
| 基线测试 | 130 passed |

先前提交：`58044786` (LXOS-005)、`6944cd9` (LXOS-003)、`5a2b1c7` (LXOS-002)、`1ebc8ef` (LXOS-001)。

## 关键缺陷：构建身份与产物不一致

现存 ISO：

* `build/iso/lxos-0.2.0-dev-amd64.iso`，mtime `2026-11-29 23:18 +0800`
* SHA256 `f8e9754d11c5bf4b6cf6c896f3c588c7d2162e78cc37021e07366c8d9ecd1752`

但同目录 `build-info.json`（mtime `2026-11-30 01:07 +0800`）声明：

* `build_id = 20261129T170716Z-58044786`
* `build_time_utc = 2026-11-29T17:07:16Z`（即 `01:07 +0800`）
* `git_commit / commit_sha = 58044786fc3eb0972661f7f7cebd76258098f907`（LXOS-005，提交时间 `00:43 +0800`，晚于 ISO）
* `commit_dirty = "dirty"`，`ci_run_id = ""`

`artifact-binding.json` 在同一时刻仍报告 `overall = PASS`。`package-manifest.json` 为 981 个包，哈希
`1c567361c72cbc643d8a03366c5d34064c9b8d1120f4825198a4f2f1932e46be`，不含任何身份/冻结字段。

结论：元数据在 ISO 构建后被重新生成，声明了更晚的提交与脏工作树，而旧绑定逻辑仍能给出 PASS。这是
LXOS-006 必须修复的 P0 问题（见 01、02 号报告）。

## 复验（LXOS-006 新逻辑作用于历史产物）

使用新的强绑定检查重新审计历史产物（输出写入临时目录，未覆盖历史证据）：

* `overall = FAIL`，31 项检查中 9 项失败，0 项 NOT VERIFIED。
* 失败项：`build_identity_present`、`build_info_required_fields`、`build_info_commit`、
  `build_info_git_commit`、`manifest_schema`、`manifest_structure_valid`、`validation_iso_size`、
  `qemu_report_readable`、`runtime_report_readable`。
* `build/iso/build-identity.json` 不存在 —— 历史 ISO 根本没有冻结身份，身份状态 **NOT VERIFIED**。

## 其他审计结论

* `lxos-build-iso` 使用“最新 mtime 的 ISO”选取产物，可能选中旧 ISO；已改为仅接受构建开始标记之后生成的 ISO。
* 旧 `build_info.py` 在构建之后读取**实时** `git commit` 与 `git status`，允许事后改写身份。
* 旧 `ci_stage_status.py` 仅支持 `RUNNING -> 终态`，不存在 PENDING、重试、尝试号与持久化校验。
* 旧中文 E2E 用 shell `echo` 造文件再宣称文本已提交 —— 伪 PASS。
* 旧网络恢复检查只要求“carrier 恢复 + 出现 deb.debian.org 字符串”，断网前证据即可满足。
* 旧可复现性检查未校验必填字段、环境、清单哈希与 `SOURCE_DATE_EPOCH`。
