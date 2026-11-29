# LX OS 0.2 软件包清单审计

审计方法：在 Debian 13 trixie 本机使用 `LC_ALL=C apt-cache policy <package>` 读取
本地官方仓库元数据；所有包名均来自 `deb.debian.org/debian` 或
`security.debian.org/debian-security` 的 `main` 组件。没有添加第三方仓库，
没有关闭 APT 签名校验（`--apt-secure=true`）。

## 1. 修正记录

| 任务书原写法 | 审计结论 | 采用 |
| --- | --- | --- |
| `polkit` / `policykit-1` | trixie 中无此二进制包（Candidate 为空） | `polkitd` |
| `dnsutils` | 已被 `bind9-dnsutils` 取代 | `bind9-dnsutils` |
| `fcitx5-configtool` | 实际包名不同 | `fcitx5-config-qt` |
| `fcitx5-gtk` | trixie 中无此包 | `fcitx5-frontend-gtk3`、`fcitx5-frontend-gtk4` |
| 浏览器 | 官方源提供 `firefox-esr` 与 `chromium` | `firefox-esr`（security 源） |

## 2. 五份清单

- `lxos-base.list.chroot`：systemd 系列、dbus、APT 工具、CA 证书、常用 shell/编辑器/
  诊断工具、DNS 客户端、SSH **客户端**、压缩工具。
- `lxos-desktop.list.chroot`：XFCE 完整组件、Thunar、GVfs/udisks2/upower、
  `polkitd`、LightDM + GTK greeter、Xorg 驱动、mesa-utils。
- `lxos-chinese.list.chroot`：`locales`、`fonts-noto-cjk`、Fcitx5 及中文附加组件、
  GTK3/GTK4/Qt5 前端、`fcitx5-config-qt`。`locales` 只在此清单出现一次。
- `lxos-network.list.chroot`：`network-manager`、`network-manager-gnome`、
  `wpasupplicant`、`wireless-tools`。
- `lxos-tools.list.chroot`：`firefox-esr`、PipeWire 音频栈、ALSA 工具。

跨清单无重复包；无 `openssh-server`、`dropbear` 等服务端；无任务书里列出的已失效包名。

## 3. 身份与安全

- 身份由 `/etc/lxos-release` 承载；Debian `/etc/os-release` 保留不变。
- 引导参数 `noroot username=lxos` 来自 live-config 已核实行为：live 用户不进入 sudo 组、
  不生成 NOPASSWD sudoers；root 密码锁定。
- 镜像内不含任何口令、密钥、token 或预置 SSH host key。

## 4. 清单与真实安装包的区分

`config/package-lists/*.list.chroot` 只是**计划安装**的输入；
`build/iso/package-manifest.txt/json` 必须由真实 chroot 的
`/var/lib/dpkg/status` 解析得到。缺失真实 status 时 `lxos-build-iso` 直接失败，
不会用计划清单伪造 manifest。

## 5. 来源证据模型（LXOS-003 修订）

dpkg status 只能证明“某个包已安装及其版本”，不能证明该 DEB 的实际下载来源。
manifest 现在区分两类事实：

- **安装事实**：来自 `dpkg status`，字段 `package` / `version` / `architecture` /
  `installed` 语义。
- **来源事实**：来自显式传入的 APT 证据，字段 `source.status` /
  `source.uri` / `source.evidence`；兼容旧消费者的 `repository` 字段保留为字符串。

来源状态及依据：

| 状态 | 依据 |
| --- | --- |
| `verified` | APT `Get:` 日志中存在与已安装名称、版本一致的下载记录，且 URI 可分类 |
| `configured` | 仅有同包历史版本下载记录，当前版本来源不完整 |
| `local` | 下载记录 URI 为 `file:` |
| `third_party` | 下载记录 URI 主机不是 `debian.org` 子域 |
| `mixed` | 同一名称/版本存在多个不同下载 URI |
| `unknown` | 只有 dpkg 状态或安装历史，没有下载证据；或签名校验失败 |

APT 源配置（`.list` 与 Deb822 `.sources`）用于判断 configured 与显式签名密钥证据，
但**不会**从当前配置反推历史安装来源。若 term.log 中出现 `NO_PUBKEY` 等失败记录，
对应下载记录不得判为 `verified`。

真实构建时 `lxos-build-iso` 会把 chroot 内 `/etc/apt`、`/var/log/apt/term.log`、
`/var/log/apt/history.log`（若存在）传给 `lxos-generate-manifest`。这些文件缺失时，
所有包来源为 `unknown`，并在 manifest 中如实记录，不会声明 Debian 官方来源。
