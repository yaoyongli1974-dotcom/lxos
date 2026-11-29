# 03 — LXOS-004 El Torito / EFI 启动结构校验

## 状态

**PASS**（真实 ISO，本地 xorriso）。

## 改动

`tools/iso_check.py`：

- `EFI boot image` 改为真实镜像候选：`boot/grub/efi.img`、`efi/boot/efi.img`、`isolinux/efi.img`；
- `EFI bootloader` 保持 x64 GRUB 路径；取消“同一个 `/EFI/boot/bootx64.efi` 同时满足两个检查”的例外；
- 新增 `EL_TORITO_CHECKS`：`El Torito catalog`、`BIOS El Torito entry`、`UEFI El Torito entry`、`EFI architecture`，并加入 `DECISIVE_CHECKS`；
- 新增 `read_eltorito()`，调用 `xorriso -indev ISO -report_el_torito plain`（退出码 0），解析 catalog、cat path、boot img 与 img path，并以 `dataclasses.asdict()` 输出 JSON；
- `check_eltorito()` 把 catalog 条目与真实 ISO 文件路径交叉验证：BIOS 项必须指向真实 BIOS bootloader，UEFI 项必须指向真实 `efi.img`，EFI architecture 要求 amd64 与 x64 bootloader 路径。

## 真实结果

`./scripts/build/lxos-validate-iso --iso build/iso/lxos-0.2.0-dev-amd64.iso --output-dir build/iso --expected-version 0.2.0-dev`：

- Overall PASS；xorriso 列出 296 个文件；
- El Torito catalog block `555123`，cat path `/isolinux/boot.cat`；
- BIOS entry #1 → `/isolinux/isolinux.bin`；UEFI entry #2 → `/boot/grub/efi.img`；
- EFI bootloader `/EFI/boot/bootx64.efi`；
- Build Info、Package Manifest 981 包 PASS；SquashFS 与 `/etc/lxos-release` 身份 PASS；
- 运行时项目仍 NOT_TESTED（不是 ISO 结构可证明的对象）。

## 测试

`tests/build/test_iso_validation.py` 的 fake xorriso 支持 `-report_el_torito` 并加入 `/boot/grub/efi.img`；11 tests PASS。
