# 贡献指南 / Contributing

从 README、架构、训练和验证记录开始。小范围提交，说明问题、行为变化、实际验证及未验证事项。中英文说明均可；现有界面、代码注释和运行消息保留英文。

```powershell
python -B -m unittest discover -s tests -v
node --check console/app.js
python -B scripts/audit_release.py
```

测试不得发送真实系统输入。使用模拟模型、窗口与输入边界、合成图像及临时存储。新增输入行为需有拒绝非法动作、失焦、停止和释放按键的验证；真实效果另需在获准环境中记录。

新增视觉规则须有正反例，不把未经许可的游戏截图加入公开测试。训练保持事件隔离，提示词变更明确记录；区分模拟回放、模型回放与真实游戏结果，不自动部署候选或覆盖基础模型。

只提交有权公开的内容，注明第三方来源及许可。不提交凭证、个人配置、原始日志、真实账号资料、模型或私人数据。AI 辅助内容同样须审阅，不伪造历史、成绩或社区活动。贡献沿用仓库 MIT；第三方内容保留其许可。

安全问题遵循 [SECURITY.md](SECURITY.md)，不在公开 Issue 中贴秘密或利用细节。讨论保持尊重，聚焦可复核事实。

English: keep changes reviewable, run the offline checks, mock OS input, preserve event-separated evaluation, document limitations, and submit only content you may publish. Do not claim a plan or simulated result as validated live behavior.
