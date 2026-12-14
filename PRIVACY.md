# Privacy and data handling

Keep real athlete workspaces outside the Skill and public repository. Never put real data in examples, tests, knowledge, issues or pull requests.

| Data or operation | Boundary |
|---|---|
| Background, goals, observations, plans, decisions | Local SQLite plus projections/history in the selected workspace. |
| Host AI and conversation | The host may receive data supplied by you or its tools. Its retention/settings/service policies are separate. Local storage does not mean the AI runs offline. |
| Local demo | Synthetic; no model key or network research required. |
| Explicit research | Bundled transport sends reviewed public queries to Crossref. Additional host browsers/connectors have separate permissions. Never search private athlete details. |
| Public knowledge export | Explicit public curation is required; schema checks cannot prove anonymity or rights. |
| Archives | Explicit file lists only. Lists are not secret detectors; changed contents still need review. |

The application does not encrypt stored data. Filesystem access, shared accounts, disk encryption and backups remain the operator's responsibility. Hash chains do not protect against full filesystem access.

Corrections preserve history. Do not enter secrets expecting a correction to erase them. To cease retaining a whole local workspace, stop writers and remove that directory and its backups through the OS after verifying the path. Host conversations, sync copies and external services require separate handling. No automated account-wide erasure is supplied.

For support, reproduce with synthetic data and share the minimum redacted command/error. Never upload databases, WAL/SHM files, tokens, raw conversations, platform inputs, full tool traces or identifiable health/training exports.

R6/R7 includes publicly attributed researchers, coaches and athletes. Those attributions are distinct from private user records. Publication date, reported historical performance and actual execution remain separate. Internal raw research responses and original platform logs are not shipped.

This preparation introduces no telemetry or automatic uploader.
