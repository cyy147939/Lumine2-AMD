# 项目介绍 / Project overview

Lumine2-AMD 是独立的 Windows 本地视觉代理实验项目，集成上游 Lumine 2 模型、窗口采集、本地控制台、带检查的键鼠动作，以及从复核样本中拟合与评估动作输出头的工具。

源码中最具体的适配面向逆水寒部分主线界面：模型提供点击 / 等待倾向，像素与界面规则定位目标，游戏自身导航承担一部分移动。该实现不能等同于通用导航、战斗规划或可靠通关。

当前贡献是桌面集成、任务规则、审核和评估工具；基础模型属于上游。预期读者是研究本地视觉代理、交互评估与受监督动作学习的开发者。没有经核验的用户量、下载量或外部影响指标。

本次离线测试通过，真实推理、训练表现及 AMD 设备兼容性未在本次复核。下一步应锁定依赖版本、准备获准的脱敏样本、复现最小环境，再扩展任务与硬件。

## GitHub About 建议

Windows 本地视觉游戏代理实验：Lumine 2 集成、Vulkan 推理路径、动作校验与受监督输出头学习。含中英文说明与离线测试；实机效果待验证。

建议主题：`game-ai`、`visual-agent`、`windows`、`vulkan`、`llama-cpp`、`supervised-learning`。主题标识代码方向，不代表效果认证。

## English

Lumine2-AMD is an independent Windows integration for local visual-agent experiments. Its source combines upstream Lumine 2 inference, capture, a local console, input checks, task-specific quest rules, reviewed-data fitting, and frozen evaluation. It targets selected Chinese-client interactions, not general navigation or game completion.

The current review verifies offline behavior with synthetic data and mocked input. It does not reproduce live inference, GPU execution, training, or gameplay. No adoption figures are claimed. The intended contribution is an inspectable desktop integration and evaluation workflow with private records and external binaries excluded.
