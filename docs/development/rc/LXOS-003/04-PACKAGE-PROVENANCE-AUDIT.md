# LXOS-003 软件包来源证据审计报告

## 1. 问题与整改目标

基线 `tools/package_manifest.py` 对每个已安装包写入：

```json
{"repository": "Debian official (main), verified via apt-secure"}
```

dpkg 状态只能证明“已安装及版本”，不能证明实际下载来源、仓库签名或历史安装来源。
本轮将安装事实与来源事实拆分，建立可追溯证据模型，无证据时统一标记 `unknown`。

## 2. 来源状态模型

新增 `tools/package_provenance.py`：

| 状态 | 含义 |
|---|---|
| `verified` | 有匹配的 APT 下载记录，且对应 source 配置具备签名证据 |
| `configured` | 当前 APT 配置存在仓库，但仅有历史版本下载记录，不能证明当前安装来源 |
| `unknown` | 只有 dpkg 状态 / apt history，或存在签名失败，无法确认来源 |
| `local` | 记录来自 `file:` 本地 DEB |
| `third_party` | 下载记录指向非 `debian.org` 的 http(s) 主机 |
| `mixed` | 同一包出现多个不同 URI，来源无法唯一确定 |

`classify_uri()` 仅把 `debian.org` / `*.debian.org` 归为 `official`；`file:` 为 `local`；
其他 http(s) 主机为 `third_party`；无法解析为 `unknown`。

## 3. 证据来源

- `parse_sources_file()`：解析传统 `.list`（`deb [options] uri suite components`）与 Deb822 `.sources`
  （URIs / Suites / Components / Signed-By / Enabled）；`trusted=yes` 不提供认证证据。
- `parse_sources_dir()`：读取 `sources.list`、顶层 `*.list` / `*.sources` 与 `sources.list.d/*`。
- `parse_apt_log()`：解析真实 `Get:` / `Hit:` / `Del:` 下载行，提取 URI、suite、component、arch、包、版本。
- `parse_apt_history()`：解析 `Install:` / `Upgrade:` / `Downgrade:`，仅作为安装证据，不推断仓库。
- `find_signature_failures()`：识别 `NO_PUBKEY`、签名无效、尚未生效、Release 过期。

`build_source_evidence(...)` 产生 `status`、`repository`、`uri`、`suite`、`component`、
`signature_verified`、`evidence`。定向签名失败只影响相关下载；无 URI 的通用失败影响全部下载。

## 4. Manifest 字段与兼容性

`tools/package_manifest.py` 变更：

- 每个包新增 `source`、`source_status`、`source_evidence`；
- `repository` 保留为字符串，由证据推导，不再硬编码；
- 文本 manifest 格式不变；
- 文档新增 `installation_facts_source`、`provenance_model`、`provenance_summary`、
  `provenance_sources_configured`、`provenance_download_records`、`signature_verification_failures`；
- CLI 保留 `--root --dpkg-status --output-dir`，新增可重复的 `--apt-sources-dir --apt-log --apt-history`。

`scripts/build/lxos-generate-manifest` 转发 APT 证据参数；`lxos-build-iso` 在找到真实 chroot
dpkg 状态后，自动传入 chroot 的 `/etc/apt`、`var/log/apt/term.log`、`var/log/apt/history.log`；
若证据文件不存在则记录警告，所有包保持 `unknown`。

## 5. 自动化测试

- 新增 `tests/unit/test_package_provenance.py`（12 项）：官方下载 verified、第三方、本地 DEB、仅 dpkg 状态 unknown、
  多 URI mixed、元数据缺失仍使用下载 URI、签名失败 unknown、无 apt 日志/history unknown、多架构、
  升级 configured、Deb822 signed-by verified、兼容字段存在。
- 扩展 `tests/build/test_package_manifest.py`：新增无证据 unknown 与官方下载证据 verified 场景，
  校验 `provenance_summary`、字符串 `repository`、不存在 `verified via apt-secure` 文案。

执行结果：`.venv/bin/python -m pytest tests/unit/test_package_provenance.py tests/build/test_package_manifest.py -q`
→ **16 passed**；ruff / mypy strict 均通过。

## 6. 文档与真实结果

`docs/development/LXOS-002-PACKAGE-AUDIT.md` 第 5 节已补充来源证据模型、APT 证据收集范围、
禁止从当前仓库配置反推历史来源、签名失败处理与构建脚本接线说明。

| 项目 | 结果 |
|---|---|
| 来源状态模型与代码 | PASS |
| Manifest 向后兼容 | PASS |
| 真实 manifest | PASS：981 包，来源为 ISO 内 `/var/lib/dpkg/status` |
| APT 下载/来源证据 | 已收集 chroot `term.log`、`history.log` 与 apt sources |
| 真实包来源验证结果 | `unknown: 981`；`verified: 0`，不声明任何未证实的 `verified` |

真实 manifest 由 ISO 内 SquashFS 提取的 `/var/lib/dpkg/status` 生成，保留了 `source`、
`source_status`、`source_evidence` 与新文档字段。当前 APT 下载记录未能逐包匹配到版本，
因此全部包保持 `unknown`，这是证据不足时的诚实结果，不是来源失败判定。`tests/chinese`
等脚本仍要求真实 manifest 存在，不会用模拟清单冒充构建结果。

## 7. 结论

P1-01、P1-02 代码级通过；真实 manifest 生成且向后兼容。供应链来源仍为 `unknown`，
因为尚无逐包可匹配的 APT 下载签名证据；不把 `unknown` 记为 `verified`。
