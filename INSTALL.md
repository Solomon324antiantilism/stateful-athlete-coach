# Installation

This is an experimental host-AI Skill and local CLI, not an autonomous service.

## Prerequisites

Python 3.10+ with SQLite FTS5; runtime and tests use the standard library. Check the interpreter you will actually use:

```sh
python -c "import sys, sqlite3; print(sys.version); print(sqlite3.sqlite_version); c=sqlite3.connect(':memory:'); c.execute('CREATE VIRTUAL TABLE probe USING fts5(text)'); print('FTS5 OK')"
```

If Windows opens a Store prompt, use your installed Python executable or `py -3`. In PowerShell use `& 'C:/path/to/python.exe' -B -X utf8 ...`. Keep one interpreter for all commands.

UTC and modern Asia/Shanghai work without external timezone data. Other IANA zones require system timezone data or the optional Python `tzdata` distribution. These additional configurations were not tested in this preparation.

## Source archive and Skill installation

Extract the source into a new directory and run README commands from its root. Do not overlay an existing release or athlete workspace. The synthetic demo should return JSON with `ok: true`; if already initialized, read/audit it or choose a fresh directory.

The Skill ZIP contains a single `stateful-athlete-coach/` directory. Extract it into a Skill directory supported by your host. Registration depends on that host; automatic discovery and live host behavior have not been verified. The entry is `SKILL.md`; the Reference workflow is bundled.

Inside the Skill, use `python scripts/coach.py`; at the source root prefix `stateful-athlete-coach/`. Real data needs an explicit `--workspace` outside the Skill and public repository. Installing files does not authorize model calls, research requests or plan changes. P6 remains hold, 0/6.

## Troubleshooting and recovery

Missing FTS5 or timezone data is a prerequisite failure; do not bypass it by changing athlete facts. A failed write must be retried with the identical envelope or handled through documented repair. Do not invent a new request ID to repeat it.

Before upgrading, stop writers and preserve a consistent backup of the entire workspace, including SQLite WAL/SHM files if present. Do not copy only a live database file. Read [architecture](stateful-athlete-coach/references/architecture.md). Immutable history protects application integrity, not confidentiality.
