# 安装与首次使用

## 选择下载包

在 [GitHub Releases](https://github.com/Solomon324antiantilism/stateful-athlete-coach/releases/latest) 下载与你的用途相符的文件。两个包都包含示例。无需同时安装。

| 文件 | 适合的用途 |
| --- | --- |
| `Stateful-Athlete-Coach-V1.0.0.zip` | 在支持本地 Skill 的 AI 助手里使用 |
| `Stateful-Athlete-Coach-Source-V1.0.0.zip` | 在本机体验、阅读源码和运行测试 |
| `SHA256SUMS-V1.0.0.txt` | 比对上面两个 ZIP 文件的 SHA-256 |

在 PowerShell 中，可以用以下命令计算下载包的摘要，和校验文件里对应文件名的那一行比对。

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\Stateful-Athlete-Coach-V1.0.0.zip
```

## 检查运行环境

需要 Python 3.10+ 和支持 FTS5 的 SQLite。请用实际运行 Skill 的 Python 执行以下命令。

```sh
python -c "import sqlite3, sys; print(sys.version); print(sqlite3.sqlite_version); db=sqlite3.connect(':memory:'); db.execute('CREATE VIRTUAL TABLE probe USING fts5(text)'); print('FTS5 OK')"
```

如果 Windows 打开应用商店，可用 `py -3` 或指定已安装的 Python 路径。在 PowerShell 中，路径带空格时使用 `& 'C:/path/to/python.exe'`。之后的命令请使用同一解释器。

核心工具只依赖 Python 标准库。UTC 和现代的 Asia/Shanghai 时间可直接使用。其他 IANA 时区可能需要系统时区数据库或可选的 `tzdata` 包。

## 在 AI 助手中使用

1. 将 Skill 压缩包解压到宿主支持的技能目录，确保 `stateful-athlete-coach/SKILL.md` 能被找到。保留其中的 `scripts`、`references` 和 `knowledge` 目录。
2. 按宿主说明启用 Skill，并确认它可以运行本机 Python。不同宿主的注册方式和权限设置可能不同。
3. 为真实训练记录选择一个独立的私人工作区，放在 Skill 和公开仓库之外。之后每次使用都指定同一个路径。

首次使用时可以这样告诉 AI。

> 使用 Stateful Athlete Coach。先确认我的私人工作区位置，再逐项了解我的训练目标和近期情况。信息不够时请问我，别把示例当作我的记录。

应用将工作区保存在本地，文件没有内置加密。宿主可能向其服务发送所读取的数据。请按需要授权，详见[隐私说明](PRIVACY.md)。

## 在本机运行示例

把源码压缩包解压到一个新目录，在能看到 `README.md` 的目录中运行以下命令。

```sh
python -B -X utf8 stateful-athlete-coach/examples/scenario.py --workspace .demo/first-run
python -B -X utf8 stateful-athlete-coach/scripts/coach.py --workspace .demo/first-run context --task daily
python -B -X utf8 stateful-athlete-coach/scripts/coach.py --workspace .demo/first-run audit
```

第一条命令使用虚构数据，返回结果中应有 `"ok": true` 和 `"synthetic": true`。已有示例时，直接运行后两条命令，或换一个新路径重新创建。示例无须联网或调用 AI。

如果你已进入安装包里的 `stateful-athlete-coach` 目录，请将命令中的脚本路径改成 `examples/scenario.py` 和 `scripts/coach.py`，并把示例工作区放在该目录之外。

## 升级与排错

- 遇到 FTS5 或时区错误时，先核对解释器和依赖。保留原始训练数据。
- 写入失败后，按[命令手册](stateful-athlete-coach/references/commands.md)用完全相同的请求重试或修复。随意更换请求 ID 可能造成重复写入。
- 升级前先停止写入，完整备份工作区，包括存在的 SQLite WAL 和 SHM 文件。请将新版解压到新目录，避免覆盖工作区。详见[存储与恢复](stateful-athlete-coach/references/architecture.md)。
