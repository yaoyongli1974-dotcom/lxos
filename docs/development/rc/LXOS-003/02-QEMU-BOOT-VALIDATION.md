# LXOS-003 QEMU 启动判定验证报告

## 1. 问题与整改目标

基线 `scripts/test/lxos-test-iso` 在 QEMU 进程创建后直接写入：

```text
QEMU launch = PASS
UEFI boot = PASS
```

进程存在只能证明虚拟机进程被创建，不能证明固件、引导程序、内核或 Live 系统启动。
本轮将启动过程拆分为五个独立阶段，并为每个阶段建立可审计证据。

## 2. 统一状态模型

新增 `tools/boot_status.py`，状态定义：

| 状态 | 含义 | 是否成功 |
|---|---|---|
| PASS | 已获得该阶段真实成功证据 | 是 |
| FAIL | 已获得明确失败证据 | 否 |
| BLOCKED | 环境、依赖或资源不足 | 否 |
| TIMEOUT | 规定时间内未取得成功证据 | 否 |
| SKIP | 按明确条件主动跳过 | 否 |
| WARN | 存在风险但不足以判定成功或失败 | 否 |
| NOT_VERIFIED | 未获得验证证据（兼容别名 NOT_TESTED / PARTIAL） | 否 |

状态计算规则：FAIL / TIMEOUT / BLOCKED  anywhere 为决定性失败；WARN / NOT_VERIFIED / SKIP
仅当影响必需阶段时才阻止 PASS。必需阶段缺失时保持 NOT_VERIFIED，绝不补全为 PASS。

退出码：

| 退出码 | 含义 |
|---|---|
| 0 | 所有必需阶段 PASS |
| 1 | FAIL / NOT_VERIFIED / SKIP / WARN |
| 2 | BLOCKED |
| 3 | TIMEOUT |
| 4 | 参数、ISO 或固件输入无效 |
| 5 | 测试内部错误 |

## 3. 启动阶段与证据

| 阶段 | 记录名 | 证据来源 | 通过条件 |
|---|---|---|---|
| A QEMU 进程 | `qemu_process` | QEMU PID 创建后 1 秒仍存活 | 进程存在；**明确声明不构成引导证据** |
| B UEFI 固件 | `uefi_boot` | `-serial file:` + `-debugcon file:`，匹配 OVMF/Tianocore/EDK II/UEFI 或 SEC/PEI/DXE | 日志出现真实固件证据 |
| C 引导程序 | `bootloader` | 串口日志匹配 GRUB/grubx64/isolinux/syslinux 或 `Booting /live/vmlinuz` | 真实引导程序输出 |
| D Linux 内核 | `kernel_boot` | `Linux version \d`、`Kernel command line:`、`Booting Linux` | 真实内核日志 |
| E Live 系统 | `live_system` | `LXOS_LIVE_SYSTEM_READY`、`Reached target graphical/multi-user`、`lxos(?:-live)? login:` | 系统级信号，独立于内核；已按真实主机名 `lxos-live` 修正 |

失败识别：`Kernel panic`、`FATAL`、`Unable to mount root` 等由 `scan_log` / `find_failure` 捕获并记为 FAIL。
OVMF 不输出串口日志不视为失败；无证据时保持 NOT_VERIFIED 或 TIMEOUT。

## 4. 代码变更

- 新增 `tools/boot_status.py`：状态归一、记录解析、阶段独立评估、退出码映射、日志扫描、证据 CLI。
- 重写 `scripts/test/lxos-test-common`：集中记录、镜像阶段结果（缺失记录映射 NOT_VERIFIED）、由 `boot_status.py` 计算 overall 与退出码。
- 重写 `scripts/test/lxos-test-iso`：
  - 参数 `--iso --timeout --output-dir --qemu --ovmf --help`；无效参数退出 4；
  - ISO 不存在/为空 → ISO 输入 FAIL；
  - QEMU 或 OVMF 缺失 → BLOCKED；
  - 超时退出码 124 → TIMEOUT（退出码 3），其他异常退出 → QEMU 执行 FAIL；
  - 日志写入 `build/test/qemu/{serial.log,ovmf-debugcon.log,qemu-stdout.log}`；
  - 报告写入 `build/test/reports/qemu-iso.json`；
  - `trap` 清理临时文件与 QEMU wrapper。
- 重写 `lxos-test-uefi`、`lxos-test-live`、`lxos-test-desktop`、`lxos-test-chinese`：均从真实报告镜像阶段，不凭空生成 PASS。

## 5. 自动化测试

新增 `tests/unit/test_boot_status.py`（7 项）与 `tests/build/test_qemu_boot.py`（7 项），使用 fake QEMU
脚本（full / silent / timeout / immediate-exit）与 fake OVMF：

| 场景 | 预期 | 覆盖 |
|---|---|---|
| QEMU 不存在 | BLOCKED（退出码 2） | 是 |
| ISO 不存在 | FAIL | 是 |
| OVMF 不存在 | BLOCKED | 是 |
| QEMU 立即退出 | FAIL | 是 |
| 仅进程启动无证据 | NOT_VERIFIED | 是 |
| 超时 | TIMEOUT（退出码 3） | 是 |
| 五阶段完整证据 | PASS（退出码 0） | 是 |
| Kernel Panic / 失败字符串解析 | FAIL | 单元级 |
| 缺失/损坏日志 | NOT_VERIFIED / FAIL | 单元级 |
| 主动跳过 | SKIP | 单元级 |
| 镜像阶段时不发明 PASS | NOT_VERIFIED | 是 |

执行结果：`.venv/bin/python -m pytest tests/unit/test_boot_status.py tests/build/test_qemu_boot.py -q`
→ **14 passed**。

## 6. 早期缺依赖预检（非最终结论）

初始环境中无 QEMU/OVMF/ISO，`make iso-test` 输出 `STATUS FAIL`、五个阶段 `BLOCKED`、
`overall = FAIL`、`exit_code = 1`，报告在 `build/test/reports/qemu-iso.json`。
该结果证明“当时未启动”，不是启动成功或失败的证据。

## 7. 真实启动实测（补充证据）

安装 QEMU/OVMF、生成真实 ISO，并补充 GRUB 字体、`console=ttyS0`、`set timeout=5` 与 GRUB
串口输出后，对最终规范 ISO 执行：

```sh
./scripts/test/lxos-test-iso \
  --iso build/iso/lxos-0.2.0-dev-amd64.iso \
  --timeout 90 --output-dir build/iso/canonical-qemu
```

结果：`STATUS: PASS`，退出码 0；`build/iso/canonical-qemu/reports/qemu-iso.json`：
`overall = PASS`，`exit_code = 0`。

| 阶段 | 状态 | 真实证据 |
|---|---|---|
| qemu_process | PASS | 进程创建且 1 秒后仍存活（明确非引导证据） |
| uefi_boot | PASS | 串口 `BdsDxe: loading Boot0001 "UEFI QEMU DVD-ROM..."` |
| bootloader | PASS | 串口 `GNU GRUB version 2.12-9+deb13u4` |
| kernel_boot | PASS | 串口 `Linux version 6.12.118+deb13-amd64` |
| live_system | PASS | 串口 `lxos-live login:` 登录提示 |

运行时可选项：XFCE 桌面、中文输入法、网络均为 `NOT_VERIFIED`，因为需要交互式 VNC/会话证据。
完整串口日志：`build/iso/canonical-qemu/qemu/serial.log`。

## 8. 结论

| 验收项 | 判定 |
|---|---|
| P0-01 QEMU 进程不冒充 UEFI | PASS（代码、测试与真实报告） |
| P0-02 UEFI 真实证据 | PASS（真实串口日志） |
| P0-03 Kernel 真实证据 | PASS（真实串口日志） |
| P0-04 Live 系统独立 | PASS（真实串口日志） |
| P0-05 超时不误报 | PASS（代码与 fake 测试） |

真实 QEMU/UEFI 启动已验证通过；交互式桌面/中文/网络运行时仍待取证。
