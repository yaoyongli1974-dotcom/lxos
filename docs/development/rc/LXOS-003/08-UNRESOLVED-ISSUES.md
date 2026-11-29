# LXOS-003 未解决问题清单

本清单记录真实构建/启动证据取得后仍未消除的项目，以及已经关闭的历史问题。
BLOCKED / NOT VERIFIED 不是 PASS；已关闭项必须有真实证据。

## 1. 已关闭的历史问题

| 编号 | 原问题 | 结果 | 证据 |
|---|---|---|---|
| U-01 | 未生成真实 ISO | **CLOSED / PASS** | `build/iso/lxos-0.2.0-dev-amd64.iso`，1137246208 字节，SHA256 `f8e9754d…cd1752` |
| U-02 | 未执行真实 `lb config` | **CLOSED / PASS** | `make iso-config-check` → `live_build_config_check: PASS`；日志在 `build/test/reports/` |
| U-03 | 未验证真实 ISO 结构 | **CLOSED / PASS** | `build/iso/validation-report.json` 关键项全 PASS，xorriso 列出 296 文件 |
| U-04 | 未验证 QEMU / UEFI 启动 | **CLOSED / PASS** | `build/iso/canonical-qemu/reports/qemu-iso.json`，五阶段 PASS，退出码 0 |
| U-05 | 未验证 Kernel / Live 系统启动 | **CLOSED / PASS** | 串口日志含 `Linux version 6.12.118+deb13-amd64` 与 `lxos-live login:` |
| U-06 | 未验证真实 SquashFS 内容 | **CLOSED / PASS** | 真实提取 SquashFS，有效 4.0 超级块，`/etc/lxos-release` 身份 PASS |
| U-07 | 真实包来源未验证 | **CLOSED（诚实结果）** | 真实 manifest 981 包；来源证据不足，全部为 `unknown`，未声明 `verified` |
| U-12 | 旧验收报告需更新 | **CLOSED** | LXOS-002/003 报告已按真实状态更新 |

真实构建期间第二轮重建因 1800 秒工具超时被终止，但未覆盖首次成功构建产物；最终 ISO
是在该真实产物上应用与 config 一致的确定性引导补丁（GRUB 字体、串口、timeout）后形成。

## 2. 仍未解决或不适用本任务的项目

| 编号 | 问题 | 状态 | 原因 | 后续动作 |
|---|---|---|---|---|
| U-08 | GitHub Actions 未实际运行 | NOT VERIFIED | 已推送代码，但未触发 `workflow_dispatch` | 手动触发并保存 run URL、阶段 JSON 与产物 |
| U-09 | 真实硬件启动未测试 | NOT VERIFIED | 无目标硬件 | 在 x86_64 UEFI/BIOS 实机写入专用硬件测试报告 |
| U-10 | 宿主机资源波动 | RISK | 构建期内存/swap 紧张，第二轮因超时中断 | 使用独立构建机或 CI runner，构建前检查 `df -h` / `free -h` |
| U-11 | fake 工具不是真实证据 | RISK | fake xorriso/QEMU 仅验证逻辑 | 真实工具已重跑全部专项命令；后续回归仍需真实工具 |
| U-13 | 交互式桌面/中文/网络运行时未验证 | NOT VERIFIED | 需 VNC/会话证据，ISO 结构与串口无法证明 | 进入 Live 会话采集截图、输入法与网络证据 |
| U-14 | 工作树未提交/推送 | CLOSED | 用户授权后已提交并推送 `6944cd9...` | 无后续动作；Tag/Release 仍需授权 |

## 3. 关于测试文件改写的说明

`tests/build/test_iso_validation.py` 在 LXOS-002 中测试了字节标记扫描逻辑；该逻辑本身是
LXOS-003-02 要求修复的缺陷。本轮保留文件名与 CLI 验证入口，重写断言以验证 xorriso 目录结构模型，
并扩展用例。没有为了让测试通过而删除有效的回归测试。

## 4. 操作边界

- 用户已明确授权为本任务安装缺失构建组件；安装仅用于本构建，不作为宿主机长期变更建议。
- 不修改 `/etc`、DNS、GRUB、内核、systemd 或网络配置。
- 不以 root 全程运行构建，除非用户显式授权并使用 `--with-sudo`。
- 不把未完成的 ISO 上传为正式产物；不推送、不打 Tag、不发布 Release，直到用户明确授权。

以上未解决项在获得真实证据前，均保持 BLOCKED / NOT VERIFIED / RISK，不得升级为 PASS。
