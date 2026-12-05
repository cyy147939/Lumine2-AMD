# 配置与本地资产

`config.example.json` 只有占位信息。复制为被忽略的 `config.local.json`，在本机替换路径，不提交本地副本。

| 字段 | 作用 |
| --- | --- |
| `assets_root` | 替换 `REPLACE_WITH_LOCAL_ASSETS_DIRECTORY`，指向含 `models` 与 `runtime` 的目录；相对路径从项目根解析 |
| `port` | 本机控制台默认端口 18764 |
| `game_paths` | 默认空对象；仅在私有配置添加真实游戏可执行文件路径 |

`LUMINE_ASSETS_ROOT`、`LUMINE_PORT` 覆盖配置；`LUMINE_CONFIG` 选择配置文件。文件布局见[安装说明](INSTALLATION.md)。不需要云 API key。

这个示例不是禁用全部自动化的开关。网页初始模式为观察；`Control game`、`--play` 及单步演示的执行选项可能发送输入。默认端口会创建监督器，历史基线与复核材料齐备时可能启动候选训练。尚无统一总运行预算设置。

运行可能在 `logs/`、`data/`、`training/continuous/` 等处生成敏感数据；它们不属于公开源码，不要将运行后完整目录再次打包。
