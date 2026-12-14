# Stateful Athlete Coach 1.0.0 验证范围

## 软件功能

本次检查使用 Windows、Python 3.12.14 和 SQLite 3.53.1，启用了 FTS5。示例数据与示例决定均为虚构。检查范围包括以下内容。

| 项目 | 核对内容 |
| --- | --- |
| 安装包 | 202 个文件，根目录为 `stateful-athlete-coach/`。从解压后的文件运行示例、日常状态查询和历史核验。 |
| 源码包 | 215 个清单文件和两个自动生成文件。核对路径和摘要，使用解压后的源码重建两个 ZIP 并逐字节比对。 |
| 资料库 | 核对 114 个知识文件与随附清单的摘要。保留 R6/R7 的来源、阅读范围和第三方权利声明。 |

`RELEASE_MANIFEST.json` 的 `runtime_baseline` 指向前一版公开源码提交。当前包中各文件的摘要以 `sha256` 字段为准。两个发行附件的整体摘要见 `SHA256SUMS-V1.0.0.txt`。

## 教练行为

AI 教练的长期行为评估尚未通过。三组场景各计划进行两次六周试跑，目前完成 **0/6**。没有可用于评分的完整记录。软件检查不能证明训练建议的有效性、连续性或安全性。

Python 3.10 是声明的最低版本。本次未覆盖该最低版本、其他操作系统、不同宿主的自动发现或所有时区。检查只覆盖本页列出的软件路径，未对本版重新运行全部回归测试。

## 本机复核

在源码根目录运行以下命令。源码导出测试会在临时目录中解包、重建并运行示例。

```sh
python -B -X utf8 tests/test_source_export.py -v
python -B -X utf8 stateful-athlete-coach/scripts/package_skill.py dist/Stateful-Athlete-Coach-V1.0.0.zip
python -B -X utf8 scripts/export_source.py dist/Stateful-Athlete-Coach-Source-V1.0.0.zip
```

在 `stateful-athlete-coach/tests` 目录中可复核安装和资料库路径。

```sh
python -B -X utf8 -m unittest -v test_integrity.IntegrityTests.test_package_contains_only_public_artifacts_and_executes test_reference_package.ReferencePackageTests.test_clean_package_routes_to_reference_and_archives_without_an_athlete
```

更多说明见[安装指南](INSTALL.md)、[隐私说明](PRIVACY.md)和[第三方权利声明](stateful-athlete-coach/THIRD_PARTY_NOTICES.md)。
