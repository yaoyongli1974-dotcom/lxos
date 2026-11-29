# 架构决策记录索引

ADR 状态含义：

- `PROPOSED`：已提出，尚未验证；
- `ACCEPTED`：已接受为当前方向，不代表系统已构建完成；
- `DEPRECATED`：不再推荐；
- `SUPERSEDED`：已被后续 ADR 取代。

**未验证的决策不标记为“已验证”**。本轮没有构建 Debian 系统、桌面或 ISO，因此除底座方向外，其余决策均保持 PROPOSED。

| 编号 | 决策 | 状态 | 验证情况 |
| --- | --- | --- | --- |
| ADR-0001 | Debian Stable 作为系统底座 | ACCEPTED | 官方版本信息已核实；系统未构建 |
| ADR-0002 | XFCE 作为第一阶段桌面基础 | PROPOSED | 未验证（0.3 阶段验证） |
| ADR-0003 | GTK4 + Python 作为自研桌面应用路线 | PROPOSED | 未验证（0.4 阶段验证） |
| ADR-0004 | Debian Package 管理自研系统组件 | PROPOSED | 未验证（打包专项验证） |
| ADR-0005 | AI 系统操作采用 Capability API + Policy Engine | PROPOSED | 未验证（0.6 阶段验证） |
| ADR-0006 | Debian Live Build 作为初始 ISO 构建候选 | PROPOSED | 未验证（0.2 阶段验证） |

决策变更必须新增或更新 ADR 并说明依据，禁止仅口头更改方向。
