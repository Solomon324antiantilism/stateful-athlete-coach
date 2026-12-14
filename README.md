# Stateful Athlete Coach

Stateful Athlete Coach 是一款供 AI 助手使用的训练管理 Skill。它把训练目标、计划、实际完成情况和恢复反馈保存在本地。换个对话，只要让 AI 读取同一个工作区，就能接着讨论这周练了什么、哪些课有调整，以及当时为什么这样安排。

[下载 Skill](https://github.com/Solomon324antiantilism/stateful-athlete-coach/releases/latest) · [安装指南](INSTALL.md) · [命令手册](stateful-athlete-coach/references/commands.md) · [使用示例](#先用示例体验)

## 从一堂训练课开始

假设你计划完成 6 组间歇，实际跑了 4 组，手表只记录到 3 组。你可以这样告诉 AI。

> 今天跑了 4 组，手表漏记了 1 组。帮我把这堂课记为部分完成，保留原计划，周末复盘时把差异列出来。

周末复盘时，原计划、你的反馈和设备记录都可以分别追溯。调整一堂课也不会自动改变长期训练目标。

## 可以做什么

| 使用场景 | Skill 如何帮助你 |
| --- | --- |
| 接着上次讨论 | 读取当前目标、训练背景、近期反馈和生效中的计划，减少重复说明。 |
| 记录训练 | 分开保存训练安排、实际活动和完成情况，支持补记、纠正与部分完成。 |
| 回顾一周 | 对照计划和执行结果，查看哪些课改过、为什么改，以及哪些信息还缺失。 |
| 调整下一阶段 | 保存个体训练模型的不同版本、依据和调整理由。长期模型更新需要你明确确认。 |
| 比较训练方法 | 查阅来源索引和研究笔记，区分资料的适用范围与个人已经采纳的安排。 |

## 开始使用

需要 Python 3.10 或更高版本，以及支持 FTS5 的 SQLite。核心程序只依赖 Python 标准库。

- **在 AI 助手中使用**　下载 [Skill 压缩包](https://github.com/Solomon324antiantilism/stateful-athlete-coach/releases/latest)，解压到宿主支持的技能目录。保留 `stateful-athlete-coach/SKILL.md` 和同级文件。按[安装指南](INSTALL.md)指定私人工作区。
- **在本机体验**　下载同一页面的 Source 压缩包，解压后在源码根目录运行下面的示例。示例使用虚构数据，无须登录 AI 服务。

## 先用示例体验

```sh
python -B -X utf8 stateful-athlete-coach/examples/scenario.py --workspace .demo/first-run
python -B -X utf8 stateful-athlete-coach/scripts/coach.py --workspace .demo/first-run context --task daily
python -B -X utf8 stateful-athlete-coach/scripts/coach.py --workspace .demo/first-run audit
```

第一条命令创建示例工作区并生成一周回顾。第二条命令查看当前训练状态，第三条核验历史记录的完整性。再次创建示例时，请换一个空目录。

## 数据和使用范围

真实训练数据请放在 Skill 和公开仓库之外的私人目录。SQLite 保存正式记录，Markdown 提供方便阅读的视图。宿主 AI 可能会收到你允许它读取的内容。请查看[隐私说明](PRIVACY.md)。

AI 根据记录提出建议，你决定如何安排训练。详见[验证范围](VALIDATION.md)与[版本说明](RELEASE_NOTES.md)。

## 进一步了解

- [Skill 入口](stateful-athlete-coach/SKILL.md) · [训练工作流](stateful-athlete-coach/references/workflows.md) · [数据结构与历史](stateful-athlete-coach/references/architecture.md)
- [资料索引](stateful-athlete-coach/knowledge/r6/README.md) · [资料整理示例](stateful-athlete-coach/knowledge/r7/daniels-population.json) · [第三方权利声明](stateful-athlete-coach/THIRD_PARTY_NOTICES.md)
- [贡献指南](CONTRIBUTING.md) · [安全报告](SECURITY.md) · [MIT 许可证](LICENSE)

原创代码、指令、示例与原创笔记采用 MIT 许可证。外部作品保留原有权利。资料库仅随附来源信息、原创笔记和研究摘要。
