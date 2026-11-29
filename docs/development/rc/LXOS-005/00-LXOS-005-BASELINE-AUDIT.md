# LXOS-005 P0 基线审计与现有能力盘点

## 1. 执行基线与边界

| 项目 | 实测结果 |
|---|---|
| 仓库路径 | `/home/yao/lxos` |
| 分支 | `main` |
| HEAD | `58044786fc3eb0972661f7f7cebd76258098f907` |
| HEAD 与任务书基线 | 一致 |
| 最近提交时间 | `2026-11-30T00:43:45+08:00` |
| 提交主题 | `feat: LXOS-004 evidence-graded provenance and El Torito boot validation` |
| `git status --short` | 空（工作区干净，无未提交变更需要保护） |
| `git diff --stat` | 空 |
| 版本 | `0.2.0-dev`（唯一来源 `VERSION`） |
| 远端 | `git@github.com:yaoyongli1974-dotcom/lxos.git` |
| 本轮执行边界 | 不 push、不建分支/Tag/Release、不覆盖用户修改、不降低既有门禁 |

执行的基线命令：

```bash
git status --short
git branch --show-current
git rev-parse HEAD
git log -1 --format=fuller
git diff --stat
cat VERSION
find .github/workflows -maxdepth 2 -type f -print
find tools -maxdepth 2 -type f -print
find scripts -maxdepth 3 -type f -print
find tests -maxdepth 3 -type f -print
```

## 2. 真实入口、调用链与已实现能力

| 能力 | 真实入口 | 真实函数/模块 | 调用链 | 当前状态 |
|---|---|---|---|---|
| ISO 构建 | `make iso-build` → `scripts/build/lxos-build-iso` → `config/live-build/auto/{clean,config,build}` | shell 脚本（`lxos_iso_filename`、`lxos_git_commit` 等位于 `scripts/build/lxos-common`） | `Makefile:88` → `lxos-build-iso` → `auto/clean` → `auto/config` → `auto/build` → `lb build noauto` → 复制 ISO → 生成 build-info/manifest → validate → bind | 已实现，真实 ISO 存在 |
| 构建信息 | `tools/build_info.py`，`scripts/build/lxos-generate-build-info` | `build_info_document()`、`utc_now()`、`main()` | `lxos-build-iso` → `lxos-generate-build-info` → `tools/build_info.py` → `build-info.json` | 已实现；缺 CI 身份、dirty、manifest/ISO 哈希字段 |
| 包清单 | `tools/package_manifest.py`，`scripts/build/lxos-generate-manifest` | `collect_provenance()`、`parse_dpkg_status()`、`write_manifest()`、`main()` | `lxos-build-iso` → `lxos-generate-manifest` → `tools/package_manifest.py` → `package-manifest.json/.txt` | 已实现；真实 981 包，全部 S0 unknown |
| APT 来源证据 | `tools/package_provenance.py` | `SourceConfig`、`DownloadRecord`、`ReleaseEvidence`、`IndexRecord`、`DebHashRecord`、`parse_sources_dir()`、`parse_apt_log()`、`parse_release_evidence()`、`parse_packages_index()`、`parse_deb_hashes()`、`build_source_evidence()`、`summarise()`、`summarise_levels()` | `package_manifest.collect_provenance()` → 上述解析器 → `build_source_evidence()` → 每包 `source` 字段 | S0–S4 已实现；真实构建缺 Get/InRelease 成功日志/DEB 文件证据 |
| ISO 结构/EFI/El Torito | `tools/iso_check.py`，`scripts/build/lxos-validate-iso` | `list_iso_files()`、`match_checks()`、`read_eltorito()`、`check_eltorito()`、`check_squashfs_contents()` | `Makefile:94` → `lxos-validate-iso` → `iso_check.py` → `validation-report.json` | 已实现；真实 ISO Overall PASS，El Torito BIOS/UEFI 独立 PASS |
| QEMU 五阶段启动 | `scripts/test/lxos-test-iso` + `tools/boot_status.py` | `boot_status.scan_log()`、`evidence_records()`、`build_document()`、`evaluate()`、`exit_code()` | `make iso-test` → shell 启动 QEMU/OVMF → HMP/serial 日志 → `boot_status` → `qemu-iso.json` | 已实现；UEFI 五阶段真实 PASS；无 BIOS 实跑 |
| 运行时桌面/中文/网络 | `tools/qemu_runtime_probe.py`，`make iso-runtime-test` | `SerialSession`、`screenshot_stats()`、`build_records()`、`main()`；`REQUIRED = xfce_desktop, chinese_display, chinese_input_environment, network_connectivity, runtime_services` | QEMU VNC + serial + monitor `screendump` → guest shell 只读命令 → `runtime-evidence.json` | 已实现静态环境+截图+进程证据；无真实拼音输入/候选/上屏，无 HTTPS/TLS/断网恢复 |
| 中文静态脚本 | `scripts/test/lxos-test-chinese` | shell `lxos_record` | 读取 `package-manifest.json` 判定包存在，动态项 NOT_VERIFIED | 已实现但只能证明包配置 |
| CI 阶段状态 | `tools/ci_stage_status.py` | `write_stage()`、`load_stages()`、`status_from_action_result()`、`stage_status()`、`final_status()`、`summarise()`、`parse_results()` | workflow 各阶段 → `stage-*.json` → `ci_stage_status.py summary` → `ci-acceptance-summary.json` | 已实现 12 阶段与 commit 绑定；缺完整生命周期字段/原子写入/合法转换 |
| 产物绑定 | `tools/artifact_binding.py` | `sha256_file()`、`read_sidecar_hash()`、`check_binding()`、`write_binding()`、`main()` | `make artifact-bind` → 重算 ISO SHA256 + 读取 build-info/validation/qemu/runtime/manifest → `artifact-binding.json` | 已实现并真实 PASS；缺 CI Run 身份、manifest SHA256、ISO 内部元数据、旧产物隔离 |
| 本地质量门禁 | `make check` | ruff / mypy / pytest / project-check / doc-check / build / package-check | `Makefile:73` | 已实现；LXOS-004 结果 117 passed，全 PASS |

## 3. 文件盘点（真实存在）

### 3.1 GitHub Actions

- `.github/workflows/iso-build.yml`：手工触发 `workflow_dispatch`；`static-check` 与 `build-iso` 两个 Job；minimal permissions；构建后上传 artifact。
- `.github/workflows/ci.yml`：Python 质量门禁；`doc_check.py` 依赖其中固定字符串。

### 3.2 Python 工具

`tools/artifact_binding.py`、`tools/boot_status.py`、`tools/build_info.py`、`tools/ci_stage_status.py`、`tools/doc_check.py`、`tools/iso_check.py`、`tools/lxos_meta.py`、`tools/package_check.py`、`tools/package_manifest.py`、`tools/package_provenance.py`、`tools/project_check.py`、`tools/qemu_runtime_probe.py` 均存在。

### 3.3 脚本与测试

- `scripts/build/`：8 个脚本；`scripts/test/`：6 个脚本。
- `tests/build/`：10 个测试文件；`tests/unit/`：7 个测试文件；`tests/integration/`：1 个测试文件。
- `docs/development/rc/LXOS-004/00-LXOS-004-MASTER-ACCEPTANCE.md` 存在，但其中仍保留 LXOS-004 执行期 HEAD `6944cd9...` 与“未提交”描述；需按当前 `5804478...` 建立新报告体系，历史事实可保留但必须明确标注。

## 4. 已实现能力 vs 本轮缺口

### 4.1 已实现，不应重复开发

- live-build ISO 构建、静态/真实配置分层、安全清理；
- xorriso 文件列表 + El Torito 结构校验；
- QEMU UEFI 五阶段证据模型；
- S0–S4 证据分级与 manifest 兼容字段；
- 运行时截图、中文环境、网络接口的真实读取；
- artifact binding 与 CI stage evidence 基础模型。

### 4.2 本轮真实缺口

1. **CI 身份与云端真实性**：未采集 `GITHUB_RUN_ID`/`GITHUB_RUN_ATTEMPT` 到 build-info 与报告；无本地 vs 云端明确区分；阶段状态缺生命周期字段与原子写入；云端 Run 未实际验证。
2. **强身份绑定**：build-info 缺 `commit_short_sha`、`iso_sha256`、`manifest_sha256`、`ci_provider/workflow/run_id/run_attempt`、`git_dirty`；binding 未校验 manifest SHA256、ISO 内元数据、旧 ISO 混入与多 ISO 歧义。
3. **中文端到端**：无真实拼音按键、候选词、上屏、保存、重开比对。
4. **网络完整性**：无 HTTPS/TLS、TCP 连接、断网/恢复、浏览器结论。
5. **供应链闭环**：真实证据缺失时全部 S0；未系统化采集 InRelease/Packages/DEB SHA256 与签名指纹，且不应在缺 Get 记录时擅自升级等级。
6. **可复现构建**：无 `tools/reproducibility_check.py`；`SOURCE_DATE_EPOCH` 仅在规划文档中写“未实现”；无双构建、无字节级/功能级比较。

## 5. 本轮需要修改/新增的文件

### 5.1 预计修改

- `.github/workflows/iso-build.yml`、`.github/workflows/ci.yml`
- `tools/ci_stage_status.py`、`tools/artifact_binding.py`、`tools/build_info.py`、`tools/package_manifest.py`、`tools/package_provenance.py`、`tools/qemu_runtime_probe.py`
- `scripts/build/lxos-generate-build-info`、`scripts/build/lxos-generate-manifest`、`scripts/build/lxos-build-iso`
- `scripts/test/lxos-test-chinese`、`scripts/test/lxos-test-common`
- `Makefile`、`README.md`、`CHANGELOG.md`
- `tests/build/`、`tests/unit/` 中相关测试

### 5.2 预计新增（仅在无等价实现时）

- `tools/reproducibility_check.py`
- 对应的 `tests/unit/test_reproducibility_check.py` / `tests/build/test_reproducibility_check.py`
- `docs/development/rc/LXOS-005/` 下 10 份报告

### 5.3 明确不重复建设

- 不新建第二套 ISO 构建脚本或 workflow；
- 不新建第二个 QEMU 启动判定模块；
- 不重写 S0–S4 语义，只扩展证据采集与报告；
- 不修改 `make check` 为包含高资源 ISO 构建。

## 6. 测试覆盖现状

- `make check` 当前 117 passed（LXOS-004 终态），覆盖现有工具、CI 工作流、artifact binding、provenance、ISO validation、boot status。
- 缺口：CI 阶段生命周期/原子写入、完整身份绑定、中文真实输入、HTTPS/TLS/断网恢复、供应链缺证据分支、可复现性比较均无专门测试。
- 本轮新增或修改的每个函数需配套测试；真实 QEMU/云端/双构建类测试必须标记 REAL / STATIC / MOCKED / NOT VERIFIED。

## 7. P0 结论

- 基线真实、HEAD 与任务书一致、工作区干净，满足 P0 起点要求。
- 所有审计目标文件均真实存在；本报告中的函数/入口均来自实际代码盘点。
- 已实现能力得到确认，本轮增量方向明确，不存在需要重写既有模块的情况。
- P0 PASS；可进入 P1。
