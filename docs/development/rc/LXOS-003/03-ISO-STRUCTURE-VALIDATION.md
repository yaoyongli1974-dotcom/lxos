# LXOS-003 ISO 结构验证报告

## 1. 问题与整改目标

基线 `tools/iso_check.py` 使用原始 ISO 字节标记扫描，例如搜索 `b"grub.cfg"`、`b"live.cfg"`。
这种方式无法证明文件真实存在、无法证明路径正确、同一字符串还可能满足多个独立检查项。
本轮改为基于 ISO9660 文件系统目录结构的验证。

## 2. 验证层次

| 层次 | 内容 | 方法 |
|---|---|---|
| 层次一 | ISO 文件有效性 | 文件存在、非空、可读、SHA256、CD001/卷标识别 |
| 层次二 | ISO 文件系统结构 | `xorriso -indev ISO -find / -type f` 得到真实文件列表 |
| 层次三 | 引导结构 | EFI 启动镜像、EFI bootloader、GRUB 配置、BIOS bootloader（可选） |
| 层次四 | Live 系统文件 | Kernel、initramfs、SquashFS、Live Boot 配置、身份文件（SquashFS 内） |

明确区分：结构完整不等于可以启动；启动成功不能代替结构检查或软件审计。

## 3. 文件检查项

`FILE_CHECKS`（每项独立，使用 `used` 集合防止同一真实路径满足两个检查）：

| 检查名 | 候选路径（小写前缀） | 是否必需 |
|---|---|---|
| `efi_boot_image` | `efi/boot/bootx64.efi`, `bootia32.efi`, `bootaa64.efi` | 是 |
| `efi_bootloader` | `efi/debian/grubx64.efi`, `efi/boot/grubx64.efi`, `efi/grub*`, `ubuntu*` | 是 |
| `grub_config` | `boot/grub/grub.cfg`, `grub/grub.cfg` | 是 |
| `live_boot_config` | `isolinux/live.cfg`, `live/live.cfg`, `live/boot.cfg`, `syslinux/live.cfg` | 是 |
| `kernel` | `live/vmlinuz` | 是 |
| `initramfs` | `live/initrd.img`, `live/initrd` | 是 |
| `squashfs` | `live/filesystem.squashfs` | 是 |
| `bios_bootloader` | `isolinux.bin`, `syslinux.bin` | 否（SKIP 并说明） |

`DECISIVE_CHECKS` 决定 overall，包含：ISO 存在、SHA256、ISO9660 类型、卷标、xorriso 可用、
ISO 文件列表、必需文件检查、Build Info、Package Manifest。可选 SKIP 与运行时 NOT_TESTED 不影响有效 ISO 的 PASS。

## 4. SquashFS 检查

仅当显式传入 `--check-squashfs-superblock` 时执行：

1. 用 `xorriso -indev ISO -osirrox on -extract /live/filesystem.squashfs <目标路径>` 提取到
   `tempfile.TemporaryDirectory`（真实 xorriso 必须启用 `-osirrox on` 并提供显式目标）；
2. 提取前检查可用磁盘至少为 SquashFS 大小的 2 倍，避免无约束解压；
3. `unsquashfs -s -no-progress` 检查超级块；
4. `unsquashfs -ll -no-progress` 查找 `/etc/lxos-release` 身份文件；
5. 提取失败、格式损坏、资源不足分别记录状态；`TemporaryDirectory` 始终清理。

结果字段：`squashfs_superblock`、`squashfs_identity`，均为可审计状态。

## 5. 输出模型与 CLI

CLI 保留 `--root --iso --output-dir --report --expected-version --json`，新增：

```text
--xorriso PATH
--unsquashfs PATH
--check-squashfs-superblock
```

报告 `validation-report.json` 包含：

```json
{
  "iso": {"path": "...", "size_bytes": 0, "sha256": "..."},
  "checks": {"iso_readable": "PASS", "iso9660": "PASS", "...": "..."},
  "overall": "NOT VERIFIED",
  "evidence_method": "xorriso ISO9660 file listing (raw byte markers are not evidence)"
}
```

退出码：PASS=0；FAIL/WARN/NOT_TESTED/NOT_VERIFIED/SKIP=1；BLOCKED=2；参数无效=4；内部错误=5。

## 6. 自动化测试

`tests/build/test_iso_validation.py` 使用 fake `xorriso` / `unsquashfs` 脚本（非真实启动证据，仅用于验证检查逻辑），
11 项测试覆盖：

- 完整列表 → PASS；
- 仅有原始字符串、无可信工具 → BLOCKED（证明字节标记不再作为证据）；
- ISO 不存在 / 空文件 / 无效格式 → FAIL；
- EFI 文件、GRUB 配置、Kernel、initramfs、SquashFS 分别缺失 → 对应检查独立 FAIL；
- 同一文件不能满足两个独立必需检查；
- xorriso 执行失败 → FAIL；
- SquashFS 超级块与身份文件检查 PASS / 损坏 FAIL；
- 运行时项目保持 NOT_TESTED；
- 权限不足 → FAIL（root 环境跳过）。

执行结果：`.venv/bin/python -m pytest tests/build/test_iso_validation.py -q` → **11 passed**。

## 7. 早期缺 ISO 预检（非最终结论）

初始环境没有真实 ISO，`make iso-validate` 输出
`ERROR: ISO not found: build/iso/lxos-0.2.0-dev-amd64.iso` 并退出 1；当时也没有 `xorriso`。
该结果证明当时不可验证，不是结构失败证据。

## 8. 真实 ISO 结构验证（补充证据）

在真实 ISO 与系统 `xorriso` / `unsquashfs` 就绪后执行：

```sh
TMPDIR=/home/yao/lxos/build/tmp \
  ./scripts/build/lxos-validate-iso \
  --iso build/iso/lxos-0.2.0-dev-amd64.iso \
  --output-dir build/iso --expected-version 0.2.0-dev \
  --check-squashfs-superblock
```

`TMPDIR` 指向磁盘分区（而非约 1.1G 空闲的 /tmp tmpfs），满足 SquashFS 大小 2 倍的资源前置条件。

`build/iso/validation-report.json` / `build/iso/final-validation.log` 结果：`Overall PASS`。

| 项目 | 结果 |
|---|---|
| 真实 ISO | PASS：1137246208 字节 |
| ISO SHA256 | PASS：`f8e9754d11c5bf4b6cf6c896f3c588c7d2162e78cc37021e07366c8d9ecd1752` |
| ISO9660 卷标 | PASS：`LXOS_020` |
| xorriso 真实文件列表 | PASS：296 个文件 |
| EFI 引导镜像 / bootloader | PASS：`/EFI/boot/bootx64.efi` |
| GRUB 配置 / live.cfg / Kernel / initrd / SquashFS | PASS |
| SquashFS 超级块 | PASS：`Found a valid SQUASHFS 4:0 superblock` |
| `/etc/lxos-release` 身份 | PASS |
| Package Manifest | PASS：981 包（来自 ISO 内真实 `/var/lib/dpkg/status`） |
| 运行时项目 | NOT_TESTED（ISO 结构无法证明运行时） |

## 9. 结论

P0-06 至 P0-09 的代码缺陷已修复，并通过 fake 工具单元测试与真实 ISO/xorriso 双重验证。
真实 ISO 结构检查全部关键项 PASS；运行时项目保持 `NOT_TESTED`，由 QEMU 五阶段报告独立验证。
