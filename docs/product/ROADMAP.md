# LX OS 研发路线图

状态取值限定为：PLANNED、IN PROGRESS、COMPLETED、BLOCKED。计划功能不得标记为已完成。

| 版本 | 名称 | 状态 | 主要交付 |
| --- | --- | --- | --- |
| 0.1 | Project Foundation | COMPLETED | 仓库、规范、Python 工程、测试、CI 基础（本轮） |
| 0.2 | Debian Base | PLANNED | Debian Stable 基础系统、Live Build 配置、ISO 构建验证 |
| 0.3 | Desktop Customization | PLANNED | XFCE 基线配置、主题、中文环境 |
| 0.4 | System Apps | PLANNED | Python + GTK4 系统应用与 DEB 包 |
| 0.5 | Alpha | PLANNED | 首个可安装测试版本、基础功能验证 |
| 0.6 | AI Assistant MVP | PLANNED | Capability API 与策略引擎最小实现 |
| 0.7 | Beta | PLANNED | 功能冻结、安装与升级流程验证 |
| 0.8 | Hardware Compatibility | PLANNED | 目标硬件矩阵测试与问题修复 |
| 0.9 | RC | PLANNED | 发布候选、回归测试、安全复核 |
| 1.0 | Stable | PLANNED | 正式稳定版与长期维护基线 |

## 说明

- 0.1 状态 COMPLETED 仅指工程基线（仓库、规范、Python 工程、测试、CI、文档）；桌面与 ISO 不属于本轮，仍为 PLANNED。
- 0.2 及之后均为 PLANNED，未开始实施。
- 若出现阻塞，状态更新为 BLOCKED 并在最终报告中说明原因。
- 状态变更必须通过专项任务与文档更新完成，不得口头宣称。
