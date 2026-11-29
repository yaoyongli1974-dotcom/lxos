# 02 — LXOS-004 软件供应链证据阶梯

## 状态

代码与测试：**PASS**。真实 S3/S4 供应链证明：**NOT VERIFIED**。

## 改动

`tools/package_provenance.py` 从“官方域名 + Get 记录即 verified”改为 S0–S4 阶梯：

- S0：`unknown` / `configured` / `conflict`，仅 dpkg 安装事实或架构冲突；
- S1：`download_observed` / `local` / `third_party`，仅真实 `Get:` 记录；
- S2：`repository_attributed`，下载记录与 Packages 索引版本/架构匹配；
- S3：`signature_verified`，Release/InRelease 有明确 `Good signature` 成功日志；
- S4：`verified`，DEB SHA256 与 Packages 索引条目一致。

新增 `ReleaseEvidence`、`IndexRecord`、`DebHashRecord`，以及 `parse_release_evidence()`、`parse_packages_index()`、`parse_deb_hashes()`、`summarise_levels()`。`signed-by` 配置不再是签名证明；架构不匹配为 `conflict`；签名失败为 `unknown` 且 `signature_verified=false`。

`tools/package_manifest.py` 增加 `--release-file`、`--packages-index`、`--deb-sha256` 可重复参数；document 增加 `provenance_level_summary`、`provenance_release_files`、`provenance_packages_index_records`、`provenance_deb_hash_records`，保留旧 `repository` 字符串与文本清单格式。

## 真实审计结果

从 canonical ISO 内 SquashFS 提取真实 `/var/lib/dpkg/status`，生成 981 包 manifest。结果：

- `provenance_summary`: `unknown: 981`；
- `provenance_level_summary`: `S0: 981`；
- `provenance_download_records: 0`；
- 验签成功与 DEB 哈希证据：0。

原因是从真实构建 chroot 复制出的 `term.log` 不含 `Get:` 行，且没有可配对的 Release 验签成功日志或 DEB 哈希清单。这是**证据不足**，不是“包一定不来自 Debian”；按任务约束不得把它写成 `verified`。

## 测试

`tests/unit/test_package_provenance.py` 覆盖 S0–S4、架构冲突、签名失败、`signed-by` 单独不成立、版本不匹配、哈希不匹配等。`tests/build/test_package_manifest.py` 验证兼容字段与 summary。定向 20 passed；完整门禁 117 passed。
