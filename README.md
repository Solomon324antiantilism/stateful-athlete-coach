# Stateful Athlete Coach

Stateful Athlete Coach 是一个供 AI 使用的训练管理 Skill。它将运动员背景、训练与恢复记录、个体训练模型、当前计划和参考资料保存在同一套可追溯的状态中，帮助 AI 在连续的训练过程中保持判断和安排的一致性。

## 它解决什么问题

- **训练信息散落在不同对话中。** 保存长期背景和训练状态，让后续分析能够接续已有信息，减少反复说明。
- **计划与实际执行容易混淆。** 分开记录原计划、实际活动和完成情况，支持部分完成、中止、补充记录与纠正。
- **训练建议缺少依据，前后容易变化。** 为模型和计划保留版本、证据与调整理由，方便回顾和讨论。
- **参考资料难以转化为适合个人的安排。** 管理来源、适用范围和不确定性，支持 AI 比较不同训练方法；导入资料不会直接改变个人计划。

## 主要功能

- 维护运动员背景、目标、偏好与约束。
- 记录训练、恢复反馈及设备观察，并保留来源。
- 建立和更新个体训练模型；模型变更须经运动员明确确认。
- 管理阶段计划，根据当前反馈调整执行安排。
- 管理 Reference 资料库，保留 R6/R7 来源索引与研究笔记。
- 生成历史周报，追溯记录、计划和决策的变化。

**当前状态：实验性项目。** Python 与 SQLite 负责状态校验和保存，训练判断由宿主 AI 完成。已有软件测试不代表训练建议的有效性或安全性已经得到验证，真实教练行为评估尚未完成。所有示例运动员和测试决定均为合成数据。

## 开始使用

要求 Python 3.10+、带 FTS5 的 SQLite。运行内核使用标准库，无须模型 SDK；宿主 AI 的权限、服务和费用单独管理。本轮核对环境为 Windows、Python 3.12.14、SQLite 3.53.1，其他平台和最低版本尚未验证。

从源码根目录执行，示例工作区应为尚未初始化的新目录：

```sh
python -B -X utf8 stateful-athlete-coach/examples/scenario.py --workspace .demo/first-run
python -B -X utf8 stateful-athlete-coach/scripts/coach.py --workspace .demo/first-run context
python -B -X utf8 stateful-athlete-coach/scripts/coach.py --workspace .demo/first-run audit
```

示例不调用真实模型、不联网。安装与 PowerShell 用法见 [INSTALL.md](INSTALL.md)。真实私人工作区须放在 Skill 和公开仓库之外。

## 能力与边界

- SQLite 是权威状态，Markdown 是投影；历史证据、计划、活动和明确执行结果分别保存。
- 模型内容更新需要固定提案及明确确认；日常执行调整不会自动改写长期模型。
- Reference 导入、质量审核、公共知识包分发和个体采纳分别管理。
- 首版保留 R6/R7 来源索引、原创短笔记和历史研究摘要。候选状态、阅读范围、未知及外部版权声明仍有效；不包含论文全文、视频或私人训练库。
- 当前版本为 `1.0.0-experimental.1`。P6 仍 hold，真实试跑 0/6；当前捕获与内容预检仍有阻断。具体证据见验证状态。

## 文档与验证

- [Skill 入口](stateful-athlete-coach/SKILL.md)、[命令合同](stateful-athlete-coach/references/commands.md)、[工作流](stateful-athlete-coach/references/workflows.md)
- [验证状态](VALIDATION.md)、[实验性发布说明](RELEASE_NOTES.md)
- [隐私](PRIVACY.md)、[第三方范围](stateful-athlete-coach/THIRD_PARTY_NOTICES.md)
- [贡献规则](CONTRIBUTING.md)、[安全报告](SECURITY.md)
- [R6 资料](stateful-athlete-coach/knowledge/r6/README.md)、[R7 资料](stateful-athlete-coach/knowledge/r7/daniels-population.json)

```sh
python -B -X utf8 -m unittest discover -s stateful-athlete-coach/tests -v
python -B -X utf8 -m unittest discover -s tests -v
python -B -X utf8 stateful-athlete-coach/scripts/package_skill.py dist/stateful-athlete-coach-1.0.0-experimental.1.zip
python -B -X utf8 scripts/export_source.py dist/stateful-athlete-coach-source-1.0.0-experimental.1.zip
```

源码与 Skill 各用其根目录 `PUBLIC_FILES.json` 明确列出文件。新文件不会自动入包。源码 ZIP 额外生成哈希清单和保留原始字节的 `.gitattributes`，不含 Git 历史、planning、.scratch、.evaluation 或原始构建指南；不要直接推送内部开发树及其历史。

原创代码、指令、合成例子与原创笔记采用 [MIT](LICENSE)。外部作品保留原权利；MIT 不授予外部论文、手册、视频的复制许可。
