# LXOS-005 APT 供应链证据闭环报告

## 1. 结论

| 项目 | 状态 |
|---|---|
| S0–S4 证据分级模型 | PASS |
| 真实 DEB 哈希采集接线 | PASS |
| canonical ISO 的供应链结论 | **S0 only（981/981 unknown）** |

## 2. 证据模型

`tools/package_provenance.py` 保留 S0–S4 语义：

- **S0 unknown**：dpkg 安装事实，无来源证据
- **S1 download_observed**：真实 `Get:` 下载记录
- **S2 repository_attributed**：Packages 索引版本/架构匹配
- **S3 signature_verified**：索引匹配 + 明确 Release 签名成功证据
- **S4 verified**：S3 + DEB SHA256 与索引一致

`Signed-By` 配置本身不构成签名成功证明；架构不匹配记为 `conflict`；第三方/本地源最高 S1。

## 3. 本轮闭环改动

- `tools/package_manifest.py` 新增 `provenance_deb_sha256()`，对 `--apt-archive-dir` 中真实 `*.deb` 计算 SHA256，生成 `DebHashRecord`。
- `scripts/build/lxos-generate-manifest` 增加可重复的 `--apt-archive-dir`。
- `scripts/build/lxos-build-iso` 把构建 chroot 中的真实证据传给清单生成器：`--release-file`、`--packages-index`、`--apt-archive-dir`、`--apt-log`、`--apt-history`。
- canonical `package-manifest.json` 已用当前代码重新生成。

## 4. 真实结果

```
package_count: 981
provenance_level_summary: {S0: 981, S1: 0, S2: 0, S3: 0, S4: 0}
provenance_summary: {unknown: 981, ...}
provenance_download_records: 0
```

真实 `build/iso/provenance/term.log` 中没有 `Get:` 行，chroot/apt 缓存中也没有可用于逐包匹配的 DEB 文件，因此没有任何包可以诚实地升到 S1–S4。这不是缺陷，而是证据不足下的正确结论。

## 5. 未验证项

- 无真实 APT Release 签名成功日志
- 无逐包 DEB SHA256 证据
- 无法给出“全部来自 Debian 官方且哈希验证通过”的结论

@999@