# 安全与隐私 / Security

控制台与模型服务绑定回环地址，控制台检查 Host / Origin。它仍是本地桌面工具，不是多用户服务；不要使用端口转发或公共反向代理暴露控制接口。

真实键鼠输入可能影响桌面。先用观察模式，保留 F8 和停止按钮，使用明确允许自动化的测试环境。模拟测试不证明停止和焦点检查在实际游戏中可靠。当前网页会话没有固定总步数或总时长；默认端口会创建连续监督器，历史基线与审核数据齐备时可能启动候选训练。

`config.local.json`、画面、日志、数据库、模型、运行库和适配器不得进入公开版本。运行日志可能包含绝对路径或画面信息，分享前逐项脱敏。发现真实凭证泄漏时先在对应服务撤销 / 轮换，再审查传播范围。

尚未配置线上仓库或私密漏洞渠道。若发布后启用私密漏洞报告，请使用该功能；否则先向维护者提出不含敏感细节的联系请求，建立私密渠道后再报告。不要编造邮箱，不把凭证、个人资料或利用详情放进公开 Issue。

报告包含受影响版本、最小脱敏复现、影响及建议。不承诺安全响应时限。发布扫描仅覆盖部分格式与已知产物；通过不代表没有任何秘密、漏洞或权利问题。

仅用于自建、离线或明确获准的自动化。预置商业游戏配置不是授权。不得加入反作弊规避或未授权在线竞争自动化。

English: keep both services on loopback, use only authorized environments, supervise real input, keep private outputs out of releases, and use a private reporting channel if established after publication. Offline tests and heuristic audits are limited evidence, not a live safety guarantee.
