# 申请表文案 / Application copy

按前文截图可见的“项目覆盖范围和影响”“如何利用订阅支持项目”及“其他信息”编写。未核验计划当前规则、资格或字数限制。姓名、邮箱、公司、职位及真实仓库地址由申请人私下填写，不加入公开仓库；不编造身份、用户量或成果。发布后才能填写实际公开 URL。本次没有提交申请。

## 项目名称 / Project name

Lumine2-AMD：AI 自动玩游戏与自主训练

Lumine2-AMD: Local Game-Agent Experiments and Supervised Action Learning

## 项目覆盖范围和影响 · 中文

我正在开发 Lumine2-AMD，一个基于上游 Lumine 2 的 Windows 本地视觉代理实验项目。现有源码包含英文控制台、窗口采集、带检查的键鼠输入、针对逆水寒部分任务界面的规则，以及从复核样本拟合和评估动作输出头的工具。默认本地推理路径配置为 llama.cpp Vulkan，旨在研究包括 AMD 在内的本地硬件运行方式。

本次公开整理已通过 47 项离线测试，覆盖动作解析、数据完整性、事件划分、拟合隔离、本地 HTTP、模拟输入保护及发布检查。这些测试不代表真实游戏成功率；本次没有复现 GPU 推理、真实训练或游戏效果。公开包不含模型、私人数据或历史实验报告，也没有经核验的采用量或下载量。我希望为研究本地视觉代理与可复现实验的开发者提供可检查的集成代码，下一步是锁定外部依赖、准备授权样本并完成实机评估。

## Scope and impact · English

I am developing Lumine2-AMD, an independent Windows integration for local visual-agent experiments based on upstream Lumine 2. Its source includes an English console, window capture, guarded input, rules for selected Sword of Justice quest interfaces, and tools for fitting and evaluating action-output adapters from reviewed examples. The default external inference path is configured for llama.cpp Vulkan, with the aim of investigating local hardware options including AMD.

The current preparation passed 47 offline tests covering action parsing, data integrity, event separation, fitting isolation, local HTTP behavior, mocked input guards, and release checks. These are not gameplay success rates. This review did not reproduce GPU inference, real training, or live gameplay, and the public package excludes models, private datasets, and historical experiment reports. I have no verified adoption figures to report. The intended value is inspectable integration code for developers studying local visual agents and reproducible evaluation. Next steps are to pin dependencies, prepare authorized fixtures, and perform live validation.

## 如何利用订阅 · 中文

我计划将订阅用于代码审阅、调试模型与控制器的接口、完善中英文说明、分析授权测试中的失败，并设计更好的回归与评估方法。近期重点包括确认模型转换和运行库版本、评估英语提示词、补齐脱敏测试样本，以及改进总运行预算和输入保护。后续再验证连续候选训练和更多硬件条件。

我会在本地验证生成的代码和建议，公开真实结果与限制，不上传凭证、账号资料或未经许可的游戏资源。订阅用于工程协助，不等同于已获得 GPU 算力、资金、效果保证或申请批准。

## Use of support · English

I would use subscription support for code review, debugging model/controller interfaces, improving Chinese and English documentation, analyzing failures in authorized tests, and designing stronger regression and evaluation methods. Near-term work includes pinning model-conversion and runtime versions, evaluating English prompts, preparing redacted fixtures, and improving total resource budgets and input safeguards, before validating continuous candidate training and additional hardware.

I will test generated code and suggestions locally and publish actual results and limitations without credentials, account information, or unlicensed game assets. Support would assist engineering work; it would not itself provide GPU compute, funding, guaranteed performance, or approval.

## 其他信息 / Additional information

中文：本项目是独立集成，不是基础模型原创项目或官方 AMD 产品。当前公开源码的离线结果与待验证能力已分开记录；可按需要提供后续经脱敏且可核验的测试摘要。

English: This is an independent integration, not an original foundation model or an official AMD product. Offline results are kept separate from capabilities awaiting live validation. I can provide further redacted, evidence-backed test summaries as the work develops.

提交前确认表单、README 与最终代码一致；如修改文件后未重测，不沿用旧测试结果。不要把上游项目的通关或性能成绩算作本项目成果。
