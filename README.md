# Lumine2-AMD：AI 自动玩游戏与自主训练

**Windows 本地游戏代理实验 · Lumine 2 集成 · 受监督动作学习**

[English](README.en.md) · [安装](docs/INSTALLATION.md) · [中文架构](docs/ARCHITECTURE.zh-CN.md) · [验证记录](VALIDATION.md) · [申请文案](docs/APPLICATION.md)

Lumine2-AMD 将本地视觉模型、Windows 游戏窗口采集、动作校验与受监督训练连接起来。代码包含英文网页控制台、通用键鼠动作协议，以及面向逆水寒部分主线界面的视觉规则和点击 / 等待策略。

这是基于上游 [LumineResearch/Lumine2](https://github.com/LumineResearch/Lumine2) 的独立集成，不是自行开发的基础模型，也不是 AMD 或游戏厂商官方产品。AMD 路径使用外部 llama.cpp 的 Vulkan 后端配置；本次没有运行 GPU 推理或游戏实测，不能据此承诺兼容性或通关效果。

## 当前状态

本版基于用户提供的真实源码包，已不再是此前的纯文档起步版。原压缩包未修改。

| 模块 | 源码中已有的实现 | 本次验证与限制 |
| --- | --- | --- |
| 本地控制台 | 英文游戏列表、状态、观察 / 控制模式、本机 HTTP API | HTTP 离线测试通过；未启动真实会话 |
| 窗口与输入 | Windows 采集、前台检查、F8 停止、失焦中断及按键释放 | 模拟输入测试通过；没有实际游戏输入测试 |
| 模型调用 | 本地 GGUF、多模态请求、Vulkan 参数与动作解析 | 解析测试通过；模型和运行库未附带 |
| 逆水寒逻辑 | 任务目标视觉规则、点击 / 等待策略、部分界面处理 | 已查阅源码；目标为特定中文客户端布局，效果未实测 |
| 受监督训练 | 审核清单、事件隔离划分、冻结特征与输出头 LoRA 拟合 | 数据校验和数学测试通过；没有真实训练 |
| 冻结评估 | 权重校验、首动作 token 对比与提示词变更检查 | 入口已有；模型评估未运行 |
| 连续监督 | 证据收集、审核、独立候选工作进程 | 依赖未附的历史基线；默认端口会创建监督服务；不自动部署候选 |
| 后台与原生采集 | 能力证明校验、窗口消息输入及可选 WGC DLL 源码 | 未编译或验收；默认启动器采用前台模式 |

**本次 47 项离线测试通过**：40 项来自上传源码，7 项新增测试覆盖公开文件检查。使用合成图像、临时存储、回环 HTTP 和模拟输入，不代表任务成功率。[完整验证范围](VALIDATION.md)

尚未验证或交付：真实游戏效果、全模型训练、强化学习、自动候选晋级、跨游戏可靠运行及 AMD 性能基准。原包中的历史分数未附对应报告、模型和数据，本版不将其列为已验证成绩。

## 快速开始

使用 64 位 Windows、CPython 3.13+ 和浏览器。本次离线检查使用 Python 3.13.3。应用使用 Python 标准库，无需 `pip install`；可选桌面界面需要 Tcl/Tk。Node.js 仅用于 JS 语法检查。

在项目根目录执行：

```powershell
python -B -m unittest discover -s tests -v
node --check console/app.js
python -B scripts/audit_release.py
Copy-Item config.example.json config.local.json
```

编辑本地配置，将 `assets_root` 占位替换为自己的模型及运行库目录。示例不含凭证，`game_paths` 默认为空。详见[外部资产与安装](docs/INSTALLATION.md)、[中文配置说明](docs/CONFIGURATION.zh-CN.md)。

```powershell
python -B scripts/doctor.py
python -B Lumine-Console.pyw
```

控制台默认地址为 `http://127.0.0.1:18764/`。缺少模型时可以打开界面，但会话不可用；首次解压后 `doctor.py` 报外部资产缺失是预期结果。它只检查文件和 GGUF 头，不证明 GPU 可用。

先选择 **Observe only**；在明确获准的环境中确认范围后，才选择 **Control game**。**F8** 或 **Stop session** 用于请求停止。`--play` 会请求真实控制，不是观察快捷入口。

## “自主训练”的边界

当前实现从复核演示中提取冻结模型特征，拟合 `output.weight` 的小型动作输出头，再比较候选的首动作 token。这不是全参数训练或强化学习；点击坐标和推进还依赖显式规则与游戏自身导航。

训练入口是 `training/train.py`，冻结评估入口是 `training/evaluate.py`。真实运行需要有权使用的 PNG、审核清单、模型和运行库。同一事件不得跨训练与测试集合；产物写入新目录，不覆盖基础模型，也不自动部署候选。[训练指南](docs/TRAINING.md)

## 目录与文档

```text
console/                 英文界面、中性矢量图和带许可字体
console_backend.py       回环 HTTP 控制台
local_engine.py          本地模型进程和动作协议
live_session.py          观察到动作的会话循环
game_window.py           Windows 采集及输入
training/                视觉规则、审核、拟合与评估
native/                  可选窗口采集 DLL 源码
scripts/                 检查、导入与打包工具
tests/                   不发送真实输入的离线测试
docs/                    中英文说明与申请文案
```

- [项目介绍](docs/PROJECT_OVERVIEW.md)、[中文架构](docs/ARCHITECTURE.zh-CN.md)、[英文架构](docs/ARCHITECTURE.md)
- [能力与证据台账](docs/STATUS.md)、[路线图](docs/ROADMAP.md)、[评估范围](docs/EVALUATION.md)
- [贡献](CONTRIBUTING.md)、[安全与隐私](SECURITY.md)、[公开发布检查](docs/PUBLIC_RELEASE.md)
- [申请表中英文草稿](docs/APPLICATION.md)、[第三方说明](THIRD_PARTY_NOTICES.md)

界面仍为英文，原中文窗口标识保留为匹配数据，不表示支持英文游戏客户端。没有经核验的用户量或采用情况。

## 使用与公开边界

本包不含凭证、个人配置、真实截图、日志、模型权重、运行库二进制或专有游戏资源。运行时可能在本机生成敏感画面与日志，不要把运行后的完整目录重新上传。

仅用于自建、离线或明确允许自动化的环境。预置商业游戏名称只标识代码目标，不构成自动化授权。不加入反作弊规避、隐蔽控制或未授权在线竞争用途。网页控制会话目前没有固定总步数或总时限，停止机制没有实机验证，不能当作无人值守服务。

保留源包的 [MIT License](LICENSE)。字体使用单独的 SIL OFL；外部模型、运行库、游戏与数据各自适用其许可。本次没有发布 GitHub 仓库或提交申请。
