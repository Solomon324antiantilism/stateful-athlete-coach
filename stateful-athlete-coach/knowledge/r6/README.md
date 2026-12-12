# R6 来源候选与三轮扩充，2026-11-21

**四体系核验已完成。** Bakken、Rubio、Lydiard 和 Daniels 的五份限定范围来源和两条关系已在独立库通过审核，并纳入 Registry v1。见 [本地发行和关系记录](systems/validation.json)。本包导入仍按现有候选流程进行。下文保留历次采集和核验的历史快照。

**审核已开始：** [首个审核切片](review-01/README.md) 保存五篇摘要的限定范围提取和
两组实践资料的一致性核查。新增七个版本，R6仍93个来源身份，共102个版本节点。
全部保持候选状态；质量审核、正式关系与发行继续独立进行。

**最新接续：再扩充两轮，各 30 次。** 新增 43 个来源身份和一个既有视频的新版本，
R6 累计 93 个来源身份、95 个版本节点。新增清单见 [两轮扩充索引](ADDITIONAL_INDEX.md)，
预算与校验见 `additional-rounds-manifest.json`。五份关键研究的 core 摘要响应保存在
本地研究目录供后续 AI 审核，取得响应不等于已阅读或审核。下文三轮记录保留为历史。

**接续状态：三轮资料扩充已完成。** 首批文件保留不变；新增
`expanded-candidates.json` 中的 37 个来源后，R6 共 50 个来源身份、51 个版本节点。
完整清单见 [来源索引](INDEX.md)，预算与异常见 `three-round-manifest.json`，筛除与去重见
`expansion-screening.json`。三轮各累计 30 次资料请求，包含失败尝试。另有三次 API
文档/连通性准备操作，不计作资料请求；因此不能将本批说成总共只有 90 次网络操作。
这是资料扩充完成，不是全部来源质量审核或 R6 完整体系验收通过。
预算验收也存在已记录的偏差：前两轮累计查询涉及 7、8 个问题，超过原定每轮 5 个；
manifest 保留完整问题集合和不合规标记，没有改写原始记录。

`candidates.json` 是 13 条真实来源的 14 个版本节点（一个视频同时保留 v1、v2），
按导入顺序排列，含短原创摘要和定位信息，使用现有 Reference node
合同。它补充 `../registry.json` 的两个历史种子，不替换种子版本，也不是已发行的
knowledge package。第三方全文、PDF 和视频未随包分发。

五个指定对象均有来源；本批没有把任何对象认定为完整体系验收通过。

| 来源组 | 当前实际范围 | 主要缺口 |
| --- | --- | --- |
| Bakken | 后续原文正文；不含手写日记图片 | 独立核查、竞赛阶段剂量与个体边界 |
| Rubio | 手册第 1–15、45–52、60–66 页返回文字 | 剩余章节、旧生理主张与适用性审核 |
| Lydiard | 基金会原则与阶段说明 | 原始完整资料、具体进阶和例外 |
| Daniels | 中距离训练目的短文 | 完整周期、处方与调整规则 |
| Painter | 记者记录的教练和运动员采访 | 原始录音、完整训练周期 |
| 高中/大学 | 一篇校报采访、三个视频线索 | 视频原作者、字幕/片段、当时水平与目的 |
| 科学/生物学 | 力量干预摘要、青年共识片段、乳酸研究线索 | 全文方法、偏倚和外推范围 |

视频节点的 `reading_state=metadata_only`，没有可观察执行片段。
简介中的学校归属也是来源陈述，尚非独立身份核验。账号当前个人最好成绩不被当作
拍摄时的运动员水平。Emhoff 论文页面只返回页脚，因此没有标成已读摘要。

`r6-school-core-video` 的简介还链接了
[YouTube 来源线索](https://www.youtube.com/watch?v=bhjtGRZX8j0)。该链接尚未读取或核验，
仅保留供下轮追溯，不能据此认定转载关系、原作者或独立佐证。

## 如何接入

在 Skill 的 `scripts` 可导入路径中，逐项调用现有 `Engine.apply` 的
`import_reference`，payload 为 `{"node": node}`。也可把每个节点包装成现有
CLI `apply` envelope。使用独立资料库路径，不需要初始化 Soul。示例：

```python
import json
from datetime import datetime, timezone
from pathlib import Path
from athlete_coach.engine import Engine

nodes = []
for name in ('candidates.json', 'expanded-candidates.json', 'additional-candidates.json',
             'review-01/nodes.json', 'systems/nodes.json'):
    nodes.extend(json.loads((Path('knowledge/r6') / name).read_text(encoding='utf-8'))['nodes'])
engine = Engine(Path('../my-reference-library'))
request_root = Path('../r6-import-requests')
request_root.mkdir(exist_ok=True)
try:
    for node in nodes:
        identity = node['id'] + '-v' + str(node['version'])
        request_file = request_root / (identity + '-request.json')
        if request_file.exists():
            envelope = json.loads(request_file.read_text(encoding='utf-8'))
        else:
            envelope = dict(
                request_id='r6-import-' + identity, session_id='r6-intake',
                at=datetime.now(timezone.utc).isoformat(),
                action='import_reference', payload={'node': node})
            # 首次提交前保存；串行运行本示例，重试复用原 envelope，包括 at。
            with request_file.open('x', encoding='utf-8') as output:
                json.dump(envelope, output)
        engine.apply(envelope)
    assert engine.audit()['ok']
finally:
    engine.close()
```

该示例为首次导入。已有 request 文件时读取并重试，不能用相同 request_id 重新生成
时间。导入只产生 candidate；阅读范围扩大时建立新版本。质量审核、正式图关系、
发行与个体采纳继续分别走原有命令。`metadata` hash 校验本节点元数据，不证明远端
全文真实性或已经阅读。许可仍为 metadata_only，不可直接用作批准的公共知识包。

## 跨体系核查方向（尚未进入正式图）

1. Bakken 与 Rubio 的阶段性有氧/专项组织可以比较；这只支持比较问题，不证明剂量可互换。
2. 乳酸代谢研究可检查 Bakken 叙述中的机制解释；它不能单独证明双阈值课表优越。
3. 青年共识用于检查成人经验转移到校队时的发育和恢复边界。
4. 力量干预研究不能直接验证视频里的核心训练；动作、强度、人群和结局都需对应。

`research-manifest.json` 保存三轮的实际请求、消耗、记录修正及十个仍开放的研究问题。
问题已在本地独立库按原有接口保存，下一复核日期为 2026-11-28。
重新使用资料时按既有 research-queue 工作流查到期项；日期到达不代表自动完成审核。
本文件中的核查方向是人工可读提案，不是正式关系或新 API。
