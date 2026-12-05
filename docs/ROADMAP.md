# 开发路线图 / Roadmap

不承诺日期。“已有”表示源文件存在；效果需独立验证。

| 阶段 | 状态 | 验收条件 |
| --- | --- | --- |
| 真实源码公开副本 | 已整理 | 保留原 ZIP，复核文档、许可与公开范围 |
| 离线回归 | 本次通过 | 47 项合成 / 模拟测试，JS 和 Python 语法检查 |
| 模型与运行库锁定 | 待完成 | 转换来源、版本、校验和、许可及 API 兼容记录 |
| 最小授权环境实测 | 待验证 | 真实动作与停止机制记录；与模拟区分 |
| 任务规则及英语提示词 | 待验证 | 获准且脱敏的正负样本、未见事件与布局回归 |
| 连续队列完整复现 | 代码已有，依赖未齐 | 合法获取的历史基线、审核流程与候选失败记录 |
| 资源及输入控制强化 | 待实现 / 待验证 | 统一步数、时长与训练预算，监督服务显式启用，实机停止及焦点竞态测试 |
| AMD 与其他设备 | 待验证 | 逐设备记录驱动、后端与结果，区分 CPU/GPU |
| 其他游戏与语言客户端 | 待验证 | 每个环境独立授权、适配、回归与效果证据 |

研究目标：未见状态恢复、长时任务、通用导航与战斗、跨游戏迁移及独立证据支持的候选晋级。不得表述为已完成的自主通关或持续性能提升。

English: source integration and offline regression are present; live runtime, prompt accuracy, GPU compatibility, resource budgets, complete continuous-learning baselines, and additional games require further work and evidence.
