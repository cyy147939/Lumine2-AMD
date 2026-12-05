# 架构说明

本页依据提供的源码整理；模块存在不等于经过实机验证。[验证记录](../VALIDATION.md)列出本次实际检查。

```mermaid
flowchart LR
  UI[英文网页控制台] --> API[回环 HTTP 接口]
  API --> Session[会话与停止处理]
  Session --> Capture[Windows 画面采集]
  Capture --> Engine[外部 Lumine 2 / llama.cpp]
  Capture --> Rules[任务视觉规则]
  Engine --> Proposal[候选动作]
  Rules --> Proposal
  Proposal --> Guard[窗口/焦点/画面/按键检查]
  Guard --> Observe[只观察与显示]
  Guard --> Input[真实输入]
  Input --> Capture
```

| 文件 | 已有职责 | 本次证据 |
| --- | --- | --- |
| `console_backend.py` | 本地 API、Host / Origin 检查、会话管理 | 合成 HTTP 测试 |
| `local_engine.py` | 本地模型进程、多模态请求、六段动作解析 | 解析测试与源码审阅，未运行模型 |
| `game_window.py` | Windows 采集、坐标转换、前台输入与按键释放 | 模拟系统函数测试 |
| `live_session.py` | 观察循环、失焦、停止、单控制器互斥 | 源码审阅，无真实会话测试 |
| `training/quest_tracker.py` 等 | 场景规则与有限点击 / 等待策略 | 源码审阅，无公开场景数据 |
| `background_window.py`、`native/` | 本地能力证明、后台采集与消息输入 | 未编译或验收 |

默认启动器采用前台模式，其他入口可能走其他路径。模型进程使用回环地址与运行时生成的随机密钥；控制台不是多用户网络服务，本机其他程序仍可能调用其接口。

## 学习与评估

```mermaid
flowchart LR
  Evidence[有权使用的画面与动作证据] --> Review[人工或限定转移规则复核]
  Review --> Manifest[事件隔离的训练/测试清单]
  Manifest --> Feature[冻结模型特征]
  Feature --> Fit[正则化输出 logits 修正]
  Fit --> Adapter[独立输出头 LoRA]
  Adapter --> Replay[冻结候选首 token 评估]
  Replay --> Report[新目录中的报告]
  Report --> Decision[人工决定是否导入]
```

`training/train.py` 拟合只使用训练行，输出 `output.weight` 适配器，不重新训练基础模型。清单要求审核标记、校验和和事件隔离留出集合；自动检查不能证明审核者填写的事实真实。

默认端口控制台会创建连续监督器，具备审核数据时可能启动候选训练；缺少历史基线无法复现完整流程。候选不自动晋级，不能将代码存在表述为已验证自主学习。

Vulkan 参数不是 AMD 性能证据。控制台会话使用无限步数设置，没有统一总时长或资源预算，需有人监督。窗口与停止检查降低误操作风险，但模拟测试无法证明真实输入始终安全。
