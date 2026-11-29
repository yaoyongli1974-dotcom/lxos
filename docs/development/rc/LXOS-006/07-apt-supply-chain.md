# P1-4 APT 供应链证据完整性

## 实现

新增 `tools/apt_provenance_verify.py`：只读审计器，**永不提升**任何包的 S0-S4 等级，只检查声明是否与
证据一致。`verify_manifest()` 检查项包括：

* 包清单结构与 `name`/`package` 兼容命名。
* `evidence_level` 与 `source_status` 的派生关系一致，等级只能是 S0-S4。
* S4 必须同时具备 `signature_verified=True`、`index_verified=True`、`hash_verified=True`、
  64 位 `artifact_sha256`、`signed_by`、证据文本；S3 必须签名 + 索引齐备。
* S0-S2 不得携带签名/哈希验证标记（防止偷偷升级）；S3/S4 不得与 `signature_verification_failures` 共存。
* 声称 S3/S4 必须有 Release 文件证据；S2+ 必须有 Packages 索引；S4 必须有 DEB 哈希记录。
* `provenance_summary` / `provenance_level_summary` 必须与从包列表重算的结果完全一致。

报告含 `status_counts`、`level_counts`、`overall`、`report_sha256`；CLI：
`apt_provenance_verify.py --manifest ... --output ...`，仅 PASS 返回 0。

## 验证

* `tests/unit/test_apt_provenance_verify.py` 10 项测试：完整证据链 PASS、S4 缺哈希 FAIL、S3 缺签名
  FAIL、伪造汇总 FAIL、缺 Release 证据 FAIL、签名失败冲突 FAIL、输入不被修改、全 S0 诚实 PASS、
  空清单 NOT VERIFIED、CLI —— 全部通过。
* 实际历史清单 `build/iso/package-manifest.json`（981 包）审计：
  `overall = PASS`，等级分布 `S0=981, S1=0, S2=0, S3=0, S4=0`（输出在 `/tmp`）。
  这是**诚实结论**：历史清单没有任何 S3/S4 声明，因此不存在虚假供应链背书；同时它也说明
  历史 ISO 没有可采信的 APT 签名/哈希证据，不能声称供应链已验证。
* 发现并修复了审计器不兼容旧清单 `package` 字段的问题（此前会误判结构 FAIL）。
