# 公开发布指南 / Public release

本版保留用户输入包的源码与许可，更新文档与公开检查。没有改动输入 ZIP，也没有复制 Git 历史、模型、运行库、私人实验数据或游戏资源。没有执行 GitHub 发布或申请提交。

## 本地复核

```powershell
python -B -m unittest discover -s tests -v
node --check console/app.js
python -B scripts/audit_release.py
python -B scripts/build_release.py --out ../Lumine2-AMD-public.zip
```

输出 ZIP 必须是仓库外的新文件。打包器先审查，再打包，排除 `.git`。任何新增运行输出都需重新审阅，不能把运行后整个目录上传。审查允许中文文档，检查常见凭证、联系方式、用户目录、已知私有产物和未知文件类型；不证明所有文件完全无风险。

## 内容与权利

公开前逐文件检查文本、隐藏文件、媒体和暂存变更；确认来源和许可。保留 MIT、字体 OFL 和第三方通知；外部资产的许可不因本包改变。若发现上游代码实际复制到本仓库，应保留相应版权、许可和修改说明，不能仅依赖本项目 MIT。

不要上传模型、运行库、真实配置、截图、存档、日志或数据库。需要演示时优先使用自建环境；商业游戏素材只能在明确允许公开的范围内使用。

历史成绩在取得代码、模型、提示词、数据划分与真实报告后才能重新引用；上游 Lumine 2 的性能不属于本集成成果。

## 用户确认后才发布

先确定实际 GitHub 账号、仓库名、公开范围和最终文件清单，再初始化 / 提交 / 推送。没有历史记录时不制造作者活动。可用 `git status --short` 与 `git diff --cached` 查看将提交的内容。

本指南只说明流程，不执行远端写入。申请表在真实 URL 存在且描述一致后填写；不保证申请资格或通过。

English: inspect the exact final files, retain applicable licenses, keep private runtime outputs excluded, and obtain the user's explicit confirmation before publishing or submitting. The archive deliberately contains no Git metadata or fabricated history.
