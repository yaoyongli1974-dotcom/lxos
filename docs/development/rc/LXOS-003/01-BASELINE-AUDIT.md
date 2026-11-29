# LXOS-003 基线审计报告

## 1. 执行命令

```sh
git status --short
git branch --show-current
git rev-parse HEAD
git log -5 --oneline --decorate
git remote -v
git show --stat --oneline 5a2b1c7bd670c4ed586ef07de12ab332a4bc0218
git log --oneline 5a2b1c7..HEAD
```

## 2. 执行结果

| 项目 | 实际值 |
|---|---|
| 仓库路径 | `/home/yao/lxos` |
| 当前分支 | `main` |
| HEAD | `5a2b1c7bd670c4ed586ef07de12ab332a4bc0218` |
| HEAD 短 SHA | `5a2b1c7` |
| 工作区 | 执行前干净（`git status --short` 无输出） |
| 基线后提交 | 无（`git log --oneline 5a2b1c7..HEAD` 无输出） |
| 远端 | `git@github.com:yaoyongli1974-dotcom/lxos.git` |
| 基线提交标题 | `feat: LXOS-002 Debian 13 live build pipeline and 0.2.0-dev baseline` |
| 历史提交 | `5a2b1c7` ← `1ebc8ef`（LXOS-001 验收）← `b5eb75a`（0.1 基线） |

结论：当前仓库正好处于任务书指定的 LXOS-003 基线，无需生成差异报告，也未触发
“HEAD 已高于基线”的分支处理逻辑。

## 3. 被审计文件确认

任务书列出的路径均存在，且未被后续提交重命名：

```text
tools/iso_check.py
tools/package_manifest.py
scripts/test/lxos-test-iso
scripts/test/lxos-test-common
scripts/build/lxos-build-iso
scripts/build/lxos-validate-iso
scripts/build/lxos-generate-build-info
scripts/build/lxos-generate-manifest
scripts/build/lxos-common
scripts/build/lxos-check-build-env
config/live-build/auto/config
config/live-build/auto/build
config/live-build/auto/clean
.github/workflows/iso-build.yml
.github/workflows/ci.yml
docs/development/rc/LXOS-002-ACCEPTANCE-REPORT.md
docs/development/LXOS-002-PACKAGE-AUDIT.md
docs/development/LXOS-002-BUILD-GUIDE.md
Makefile
```

调用关系确认：

- `make iso-validate` → `scripts/build/lxos-validate-iso` → `tools/iso_check.py`。
- `make iso-manifest` / `lxos-build-iso` → `scripts/build/lxos-generate-manifest` → `tools/package_manifest.py`。
- `make iso-test` → `scripts/test/lxos-test-*` → `lxos-test-common` → `tools/boot_status.py`（本轮新增）。
- `make iso-config-check` → `scripts/build/lxos-check-live-build-config`（本轮新增）→ `config/live-build/auto/config`。
- CI 基础门禁仍由 `make check` 驱动，ISO 专项阶段证据由 `tools/ci_stage_status.py` 写入。

## 4. 基线缺陷确认

| 缺陷 | 基线位置 | 审计证据 |
|---|---|---|
| QEMU 启动即记录 UEFI PASS | `scripts/test/lxos-test-iso` | QEMU 进程创建后立即 `lxos_record "QEMU launch" PASS` / `"UEFI boot" PASS` |
| 原始字节标记当结构验证 | `tools/iso_check.py` | `MARKERS` 字典扫描 `b"grub.cfg"`、`b"live.cfg"` 等 |
| 无证据来源声明 | `tools/package_manifest.py` | 全部包硬编码 `repository: "Debian official (main), verified via apt-secure"` |
| 静态/真实配置混淆 | `auto/config --check` + Makefile | `iso-config-check` 实际只跑静态检查 |
| 报告事实过期 | LXOS-002 验收报告 | 记录审计 HEAD `1ebc8ef...` 与“本轮改动尚未提交” |
| 状态/退出码不统一 | 各测试脚本 | BLOCKED→1、PARTIAL→0，未区分 TIMEOUT/输入错误 |

## 5. 执行环境事实

| 检查项 | 结果 |
|---|---|
| OS | Debian 13 trixie 13.8，x86_64 |
| Python | 系统 3.13.5 无 pytest/ruff/mypy；`.venv/bin/python` 具备全部工具 |
| `lb` | 不存在 |
| `debootstrap` | 不存在 |
| `xorriso` | 不存在 |
| `mksquashfs` / `unsquashfs` | 不存在 |
| `qemu-system-x86_64` | 不存在 |
| OVMF 固件 | 不存在 |
| `/dev/kvm` | 存在且可访问 |
| 磁盘可用 | 约 25–26 GiB（`/home`） |
| 内存 | 总 7920 MiB，执行期可用约 3.6 GiB |
| 网络 | deb.debian.org HTTP 200 |

## 6. 决策与边界

- 从真实基线直接整改，不执行 `git reset --hard`、`git clean -fdx`、分支切换或覆盖构建产物。
- 不宿主机全局安装依赖；缺失工具一律记录 BLOCKED。
- 不重复建设已有的 Live Build 入口、包清单、系统身份、ISO 验证入口或 QEMU 测试入口。
- 不删除原有有效测试；被重写的文件仅替换了“以标记字符串证明文件存在”的错误断言。
- 本轮不推送、不打 Tag、不发布 Release。
