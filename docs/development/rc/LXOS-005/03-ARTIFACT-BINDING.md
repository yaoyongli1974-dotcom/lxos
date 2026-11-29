# LXOS-005 构建产物身份绑定报告

## 1. 结论

本地 artifact binding：**PASS**。

`build/iso/artifact-binding.json` 包含 12 项检查与 5 个报告文件的 SHA256 映射。绑定对象为当前仓库中的真实 canonical ISO 与真实报告，不是模拟数据。

## 2. 强身份字段

`tools/build_info.py::strong_build_info_document()` 从真实文件与 git 状态生成：

| 字段 | 当前值 |
|---|---|
| `project` | LX OS |
| `version` | `0.2.0-dev` |
| `commit_sha` | `58044786fc3eb0972661f7f7cebd76258098f907` |
| `commit_short_sha` | `58044786` |
| `commit_dirty` | `dirty`（本轮 LXOS-005 修改未提交） |
| `build_time_utc` | 生成时 UTC |
| `build_environment` / `build_type` | `local` / `local` |
| `iso_sha256` | `f8e9754d11c5bf4b6cf6c896f3c588c7d2162e78cc37021e07366c8d9ecd1752` |
| `manifest_sha256` | `1c567361c72cbc643d8a03366c5d34064c9b8d1120f4825198a4f2f1932e46be` |
| `manifest_package_count` | 981 |
| `ci_*` | 本地为空字符串，不伪造云端身份 |

`SOURCE_DATE_EPOCH` 若存在会用于时间戳，支持可复现构建场景。

## 3. 绑定检查

`tools/artifact_binding.py` 重新计算 ISO SHA256 并交叉校验：

- ISO 存在、`.sha256` sidecar 一致
- build-info 可读、commit 等于 `--expected-commit`
- validation 报告整体 PASS 且 hash/size 与 ISO 一致
- QEMU 报告整体 PASS
- runtime 报告整体 PASS 且 version/hash 与 ISO 一致
- manifest 可读、version 与 package_count 有效
- `report_sha256`：`build_info`、`manifest`、`qemu`、`runtime`、`validation`

运行命令：

```
./tools/artifact_binding.py --expected-commit "$(git rev-parse HEAD)"
```

## 4. 旧 ISO 隔离与诚实说明

- canonical ISO 在 LXOS-003 期间由 `5a2b1c7` 构建，经确定性补丁（GRUB 字体、串口、`set timeout=5`）后提升为正式产物；这些补丁已包含在 `58044786` 的源码中。
- `build-info.json` 已用当前代码重新生成，记录 `58044786`；`commit_dirty=dirty` 如实反映本轮未提交修改。
- `package-manifest.json` 已用当前 S0–S4 代码重新生成，不再保留 LXOS-004 之前的旧格式。

## 5. 未验证项

云端 run id / attempt / actor 绑定尚未产生真实证据，因为 GitHub Actions 未实际运行。

@998@