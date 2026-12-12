# Archive an existing pack

Verify every listed checksum and reject traversal/out-of-root paths before
copying or importing. Read validation, gaps, correction notices and quarantine.
Preserve the original package unchanged in the explicit local library; keep
canonical source files and manifests outside distributable skill instructions.

Map acquisition records to the runtime's actual node schema. Use stable local
IDs, version 1 for new sources, source-only tags until knowledge extraction,
and an explicit unresolved population/quality/applicability when not reviewed.
Provisional discovery topics belong in retained metadata, not invented enum tags.
Do not manufacture a substantive source claim to satisfy a required statement:
use an explicit cataloguing note with `statement_kind=ai_extraction`.

For a retained Markdown file, use `prepare-import metadata.json source.md
prepared.json`; its hash identifies those bytes, not the remote article. A card
that contains only metadata remains `reading_state=metadata_only` even though
its local file is hashed. Machine-converted full text with no human/AI source
review has `reading_state=unknown`, not `full_text`. Put exact processing and
relative original/Markdown locations in `intake.processed_scope` and `locator`.
For link-only records use the existing `--metadata-only` mode.

Apply each prepared node through an `import_reference` envelope carrying stable
request/session IDs and timezone-aware time. Preserve per-item receipts. Stop
on unexpected validation or version conflicts; inspect before continuing. A
multi-item run can be partially committed: record completed keys and resume
with identical envelopes, never claim batch atomicity. Do not edit database rows.

Check candidate counts and actual `reference` results, query representative
authors/topics, run `audit`, and replay identical input to verify no duplicate
sources. Keep a source-ID-to-key/file mapping, runtime fingerprints and retained
package checksums. Separate the quarantine queue from eligible intake. Never
promote status based on download or checksum success.
