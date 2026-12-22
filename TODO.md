# 项目待办

本文件是任务编号、优先级和状态的唯一索引。[PLAN.md](PLAN.md) 记录第一版的产品范围和验收目标，[实施计划模板](docs/plans/TEMPLATE.md) 用于编写单项任务的技术方案。

## 任务清单

| ID | Title | Type | Priority | Status | Dependencies | Plan | Created | Updated | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| T001 | 实现第一版个人求职看板 | Feature | P1 | Done | — | [详细实施计划](docs/plans/T001-personal-job-board.md) | 2026-12-21 | 2026-12-21 | 看板、收藏、设置和 Windows 调度已实现。用户确认网页服务关闭后的定时采集成功，人工验收通过。 |
| T002 | 接入宁波招考网关键词采集 | Enhancement | P1 | Done | T001 | [实施与验证](docs/plans/T002-nbzhaokao-keywords.md) | 2026-12-21 | 2026-12-21 | 验收库两轮手动采集成功，首轮新增 11、更新 4，重跑无变化。关闭网页服务后的 Windows 定时采集通过，用户确认验收通过。 |
| T003 | 增加看板服务启动脚本 | Enhancement | P2 | Done | T001 | [实施与验证](docs/plans/T003-service-startup.md) | 2026-12-21 | 2026-12-21 | 22 项单元测试通过，用户确认人工验收通过。 |
| T004 | 后台启动看板并提供独立关停脚本 | Enhancement | P2 | Done | T003 | [实施与验证](docs/plans/T004-service-lifecycle.md) | 2026-12-21 | 2026-12-21 | 按键退出后首页仍可访问，独立关停和重启已验证。22 项单元测试通过，用户确认验收通过。 |
| T005 | 改版求职看板首页布局 | Enhancement | P2 | Done | T001 | [实施计划](docs/plans/T005-board-layout.md) | 2026-12-22 | 2026-12-22 | 25 项测试通过。用户查看新版首页并确认布局验收通过。 |
| T006 | 设置与采集打开缓慢，且计划任务错误显示原始 CLIXML | Bug | P2 | Done | T001 | [实施计划](docs/plans/T006-settings-schedule-status.md) | 2026-12-22 | 2026-12-22 | 28 项测试通过。用户查看新版设置页并确认验收通过。 |
| T007 | 设置页手动采集后运行状态未自动更新 | Bug | P2 | Done | T001 | [实施与验证](docs/plans/T007-settings-run-status.md) | 2026-12-22 | 2026-12-22 | 29 项单元测试及隔离联测通过。用户确认采集结束后设置页自动更新状态、数量和来源记录，验收通过。 |

## 类型

- `Feature` 新功能
- `Bug` 缺陷修复
- `Enhancement` 功能优化
- `Refactor` 代码重构
- `Test` 测试
- `Docs` 文档
- `Maintenance` 维护

## 优先级

- `P0` 紧急且关键
- `P1` 高优先级
- `P2` 普通优先级
- `P3` 低优先级

## 状态

| 状态 | 含义 |
| --- | --- |
| Backlog | 已记录，等待规划 |
| Planning | 制定或审阅实施计划 |
| Ready | 实施计划已确认，等待实施 |
| In Progress | 正在实施 |
| Review | 正在审查变更 |
| Testing | 正在验证 |
| Pending Acceptance | 等待人工验收 |
| Done | 适用的验证和验收已通过 |
| Blocked | 有阻塞条件，暂停推进 |
| Cancelled | 已取消 |

## 维护规则

- 按顺序分配唯一编号，完成、取消或归档后仍保留编号。
- 用任务编号记录依赖，无依赖填“—”。计划确认前核对范围、依赖和验收条件。
- 状态或优先级变化时更新日期。暂停时记录原因，阻塞时同时记录影响和恢复条件。
- 在实施计划中记录技术决策、验证结果及遗留事项，在此保留简短备注和链接。
- 保留完成及取消任务的历史。归档时从这里保留归档入口。
