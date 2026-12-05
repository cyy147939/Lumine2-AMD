# 本次验证记录 / Validation

日期：2026-12-05。环境：64 位 Windows，CPython 3.13.3、Node.js v22.14.0。对象：用户提供源码 ZIP 的独立公开副本，不是原电脑安装。

## 检查范围

本次公开副本为 96 个文件；47 项测试由 40 项输入测试与 7 项新公开审查测试组成。

| 项目 | 本次结果 |
| --- | --- |
| `python -B -m unittest discover -s tests -v` | 47 项离线测试通过，无跳过 |
| Python AST 语法解析 | 50 个 `.py` / `.pyw` 文件通过，不执行应用入口 |
| `node --check console/app.js` | 通过 |
| `python -B scripts/audit_release.py` | 公开副本无扫描发现；不是完整保密或权利保证 |
| Markdown 相对链接 | 45 个本地文件链接通过；不检查远端或页内锚点 |
| 示例配置 | 仅资产目录占位、默认端口与空游戏路径映射 |
| `scripts/doctor.py` | 平台检查通过，7 项外部模型 / 运行库缺失，符合本包排除范围；退出失败是预期 |

测试使用合成 PNG、临时存储、伪 HTTP 控制器与被替换的输入函数。新增回归覆盖双语文档、私有训练产物、本地配置、未知二进制、模拟凭证脱敏报错、联系方式与非法 UTF-8 文本。

## 未验证事项

没有启动真实控制台会话、采集用户窗口、发送真实键鼠输入、运行模型、训练适配器或测试 AMD GPU。没有编译原生 DLL、运行 GitHub Actions 或复核英语提示词效果。没有原始模型、数据、报告和日志，无法复核输入文档的历史成绩及原机器文件保持情况；本版不沿用这些结论。

外部资产版本尚未锁定。停止与焦点保护只通过模拟测试，未证明实机可靠；会话无固定总时长 / 总步数，连续监督器在默认端口自动创建。

输入 ZIP 的 89 个文件与检查副本逐项比较一致，公开副本保留全部 89 个文件；游戏、推理与训练源码字节未改动。变更的原有可执行代码仅为公开审查脚本，另新增审查测试。最终 ZIP 的条目、CRC 和 SHA-256 核对结果由仓库外的交付记录保存；不包含工作过程文件或旧起步版。

English: the 47 passing tests cover offline boundaries, not gameplay or GPU performance. Original historical scores and machine-preservation claims cannot be reproduced from this input. Re-run validation after any implementation or dependency change.
