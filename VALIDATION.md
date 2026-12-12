# Validation scope

## Baseline evidence

Sanitized local evidence for `3cd62ee` records 197 matching files and 391 unique passing test IDs for both source and clean package, assembled from an interrupted discovery run and same-byte resumed runs; final recovery exit 0. Baseline archive SHA-256: `be9010c7c8bc08c70e0a6b2ee908a470a4b61221a9e5fc7f18ef5dc63f662772`.

The full suite was not rerun for this preparation, and internal evidence is not published. Baseline independent review covered its Windows projection fixes, not this new patch.

## Behavior gate

As of 2026-12-12, P6 capture and content preflights are hold. Real pilot runs 0/6; host/gate/response/scoring execution counts are zero for that batch. A process exit 0 did not establish verified capture or acceptable content. No model evaluation or training-effectiveness claim is added.

## Preparation checks

```sh
python -B -X utf8 -m unittest discover -s stateful-athlete-coach/tests -p test_public_package.py -v
python -B -X utf8 -m unittest discover -s tests -v
python -B -X utf8 stateful-athlete-coach/scripts/package_skill.py dist/skill.zip
python -B -X utf8 scripts/export_source.py dist/source.zip
```

Completed 2026-12-12 on the environment below:

| Check | Actual result |
|---|---|
| New Skill packaging tests | 3 passed, exit 0; 4.740 seconds |
| Source-export test | 1 passed, exit 0; 3.327 seconds; checks exact names/hashes and byte-preserving Git attributes, rebuilds Skill, reproduces source ZIP byte-for-byte, runs extracted synthetic demo |
| Existing affected integrity packaging test | 1 passed, exit 0; 1.238 seconds |
| Existing affected Reference package installation test | 1 passed, exit 0; 9.787 seconds |
| Public file syntax, links and rights inventory | 215 selected files; Python/JSON parsed; no unshipped Markdown links; all 114 knowledge-file hashes matched |
| Limited content pattern scan | No user-home paths, private-key headers or common GitHub/OpenAI token patterns found; not a complete privacy proof |

The two affected existing checks were run as:

```sh
# From stateful-athlete-coach/tests:
python -B -X utf8 -m unittest test_integrity.IntegrityTests.test_package_contains_only_public_artifacts_and_executes -v
# From repository root:
python -B -X utf8 -m unittest discover -s stateful-athlete-coach/tests -p test_reference_package.py -v
```

Red/green evidence: an unlisted synthetic private note entered the old archive and is now excluded; a missing approved input previously replaced an existing archive with partial bytes and now preserves it; noncanonical/duplicate paths previously succeeded and are now rejected. The source-export test first failed because no exporter existed, then passed through extraction and rebuilding. A later assertion exposed missing Git byte-preservation rules; the exporter now generates `.gitattributes` and includes it in the hash receipt.

One initial integrity-test attempt failed before execution because the sandbox could not create its synthetic temporary directory. Repeating that affected test with the needed filesystem permission passed. An intermediate test invocation had a child-process output-decoding warning; child commands now explicitly use UTF-8, and the final run above had no warning.

These checks use disposable synthetic workspaces, never personal records or original platform logs. No full runtime regression was rerun.

## Limits

Checked environment: Windows, Python 3.12.14, SQLite 3.53.1, FTS5. Python 3.10 is the declared minimum, not separately tested here. Linux/macOS, extra timezone data, host discovery, live behavior and GitHub CI are not verified. No independent type checker is configured.

Independent Standards/Spec review of this patch was not performed. Self-review and automated checks do not substitute for it.
