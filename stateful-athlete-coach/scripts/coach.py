#!/usr/bin/env python3
"""Command line interface; all mutating payloads carry explicit provenance."""
import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

from athlete_coach.engine import Engine, PAYLOADS
from athlete_coach.schema import SCHEMA, ValidationError, validate
from athlete_coach.practice import validate_practice
from athlete_coach.store import Conflict, atomic
from athlete_coach.reference_intake import metadata_digest
from athlete_coach.knowledge_package import prepare as prepare_knowledge_package
from athlete_coach.inputs import StaleInputs
from athlete_coach.research import run
from athlete_coach.task_context import BudgetExceeded, OBJECT_KINDS, TASKS, encode


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, help="Private athlete directory outside skill")
    sub = parser.add_subparsers(dest="command", required=True)
    apply = sub.add_parser("apply", help="Apply an audited command envelope")
    apply.add_argument("input", type=Path)
    ctx = sub.add_parser("context", help="Bounded daily context; excludes weekly reports")
    ctx.add_argument("--session")
    ctx.add_argument("--strategic", action="store_true")
    ctx.add_argument('--task', choices=TASKS)
    ctx.add_argument('--as-of')
    ctx.add_argument('--max-bytes', type=int, default=32768)
    ctx.add_argument('--from-date')
    ctx.add_argument('--to-date')
    read = sub.add_parser('read-object', help='Read one exact authoritative object version')
    read.add_argument('kind', choices=OBJECT_KINDS)
    read.add_argument('id')
    read.add_argument('--version', type=int, required=True)
    summary = sub.add_parser('summarize-training')
    summary.add_argument('--start', required=True)
    summary.add_argument('--end', required=True)
    effective = sub.add_parser('effective-record')
    effective.add_argument('record_id')
    audit = sub.add_parser("audit")
    audit.add_argument("--decision")
    sub.add_parser("repair", help="Restore derived current projections after a crash")
    search = sub.add_parser("search")
    search.add_argument("terms", nargs="+")
    reference = sub.add_parser("reference", help="Inspect a specific node, review and graph edges")
    reference.add_argument("key")
    package_view = sub.add_parser('knowledge-package')
    package_view.add_argument('id')
    package_view.add_argument('--version', type=int, required=True)
    records = sub.add_parser("records", help="Read an indexed range of authoritative raw records")
    records.add_argument("--from-date", required=True)
    records.add_argument("--to-date", required=True)
    records.add_argument("--limit", type=int, default=50)
    research = sub.add_parser("run-research", help="Execute one prepared metadata query")
    research.add_argument("research_id")
    research.add_argument("--session-id", required=True)
    research.add_argument("--at", required=True)
    research.add_argument('--round-id')
    research.add_argument('--question-id')
    queue = sub.add_parser('research-queue', help='Inspect pending questions or one version history; no network')
    queue.add_argument('--as-of')
    queue.add_argument('--question-id')
    queue.add_argument('--term',action='append',default=[],help='Match public terms locally; repeat for alternatives')
    queue.add_argument('--reference',action='append',default=[],help='Match exact Reference keys; repeat for alternatives')
    round_view = sub.add_parser('research-round', help='Read the fixed budget, reservations and receipts')
    round_view.add_argument('id')
    export = sub.add_parser("export-registry", help="Export public released metadata only")
    export.add_argument("output", type=Path)
    knowledge = sub.add_parser('export-knowledge-package')
    knowledge.add_argument('manifest', type=Path)
    knowledge.add_argument('output', type=Path)
    schema = sub.add_parser("export-schemas")
    schema.add_argument("output", type=Path)
    prepare = sub.add_parser("prepare-import", help="Hash an authorized local source; never infer its claims")
    prepare.add_argument("metadata", type=Path)
    prepare.add_argument("source", type=Path, nargs='?')
    prepare.add_argument("output", type=Path)
    prepare.add_argument('--metadata-only', action='store_true')
    args = parser.parse_args(argv)
    engine = None
    try:
        if args.command == 'export-knowledge-package':
            if args.manifest.stat().st_size > 2_000_000:
                raise ValidationError('knowledge manifest exceeds size limit')
            package = prepare_knowledge_package(json.loads(args.manifest.read_text(encoding='utf-8-sig')))
            atomic(args.output, json.dumps(package, ensure_ascii=False, indent=2) + '\n')
            result = {'path': str(args.output), 'content_hash': package['content_hash']}
        elif args.command == "export-schemas":
            document = {**SCHEMA, "$defs": {**SCHEMA["$defs"], **{
                "command_" + key: value for key, value in PAYLOADS.items()}}}
            atomic(args.output, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
            result = {"schema": str(args.output)}
        elif args.command == "prepare-import":
            node = json.loads(args.metadata.read_text(encoding="utf-8-sig"))
            if not isinstance(node, dict):
                raise ValidationError('metadata must be an object')
            if 'intake' in node:
                validate(node['intake'], 'intake')
            if args.metadata_only:
                if args.source is not None:
                    raise ValidationError('metadata-only intake does not accept a source file')
                node['intake'] = dict(reading_state='metadata_only', processed_scope='Metadata only; no source bytes acquired',
                    hash_basis='metadata', permission_basis=node.get('intake', {}).get('permission_basis', node.get('license', 'unknown')))
                node['content_hash'] = metadata_digest(node)
            else:
                if args.source is None:
                    raise ValidationError('source file required unless --metadata-only')
                if args.source.suffix.lower() not in (".md", ".txt", ".pdf", ".html", ".json", ".csv"):
                    raise ValidationError("unsupported source format; use a link/metadata packet for video")
                if args.source.stat().st_size > 50_000_000:
                    raise ValidationError("source exceeds 50 MB local intake limit")
                node['content_hash'] = hashlib.sha256(args.source.read_bytes()).hexdigest()
                node.setdefault('intake', dict(reading_state='unknown', processed_scope='File hashed only; reading and extraction not verified',
                    hash_basis='source_bytes', permission_basis=node.get('license', 'unknown')))
                node['intake']['hash_basis'] = 'source_bytes'
            validate(node, "node")
            validate_practice(node)
            atomic(args.output, json.dumps(node, ensure_ascii=False, indent=2) + "\n")
            result = {"candidate_packet": str(args.output), "content_hash": node["content_hash"],
                      "note": "Source bytes stay local. AI must review citations and extracted claims."}
        else:
            if not args.workspace:
                raise ValidationError("--workspace is required")
            engine = Engine(args.workspace)
            if args.command == "apply":
                if args.input.stat().st_size > 2_000_000:
                    raise ValidationError("command envelope exceeds 2 MB")
                result = engine.apply(json.loads(args.input.read_text(encoding="utf-8-sig")))
            elif args.command == 'research-queue':
                result = engine.research_queue(as_of=args.as_of,question_id=args.question_id,
                    terms=args.term,reference_ids=args.reference)
            elif args.command == 'research-round':
                result = engine.research_round(args.id)
            elif args.command == 'summarize-training':
                result = engine.summarize_training(args.start, args.end)
            elif args.command == 'effective-record':
                result = engine.effective_record(args.record_id)
            elif args.command == "context":
                result = engine.context(args.session, args.strategic, task=args.task,
                                        as_of=args.as_of, max_bytes=args.max_bytes,
                                        from_date=args.from_date, to_date=args.to_date)
                if args.task:
                    sys.stdout.buffer.write(encode(result))
                    return 0
            elif args.command == 'read-object':
                result = engine.read_object(args.kind, args.id, args.version)
            elif args.command == "audit":
                result = engine.audit(args.decision)
            elif args.command == "repair":
                result = engine.repair()
            elif args.command == "search":
                result = engine.search(args.terms)
            elif args.command == "reference":
                result = engine.inspect_reference(args.key)
            elif args.command == 'knowledge-package':
                result = engine.inspect_knowledge_package(args.id, args.version)
            elif args.command == "records":
                result = engine.record_history(args.from_date, args.to_date, args.limit)
            elif args.command == "run-research":
                if bool(args.round_id) != bool(args.question_id):
                    raise ValidationError('provide --round-id and --question-id together')
                binding = dict(round_id=args.round_id,question_id=args.question_id) if args.round_id else None
                result = run(engine, args.research_id, args.session_id, args.at, round_binding=binding)
            elif args.command == "export-registry":
                result = export_registry(engine, args.output)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValidationError, Conflict, sqlite3.Error, OSError, ValueError, KeyError) as exc:
        if isinstance(exc, BudgetExceeded):
            sys.stderr.buffer.write(encode(dict(error='budget_exceeded', requested_bytes=exc.requested,
                                                required_bytes=exc.required)))
            return 2
        error = {'error':type(exc).__name__, 'message':str(exc)}
        if isinstance(exc, StaleInputs):
            error.update(error='stale_inputs', differences=exc.differences)
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 2
    finally:
        if engine:
            engine.close()


def export_registry(engine, output):
    # Strict allowlist avoids exporting decisions, athlete notes and private edges.
    latest = engine.store.get("registry", "public")
    if not latest:
        raise Conflict("no public registry release")
    nodes = []
    for key in latest["keys"]:
        row = engine.db.execute("SELECT r.body,s.status FROM references_store r JOIN reference_status s "
                                "ON r.key=s.key WHERE r.key=?", (key,)).fetchone()
        if row and row[1] == "released":
            node = json.loads(row[0])
            # Editorial applicability/AI reviews can contain athlete-specific details.
            # Only source bibliographic metadata is distributable automatically.
            nodes.append({k: node[k] for k in ("id", "version", "namespace", "tags", "layers", "title",
                "url", "authors", "published", "retrieved_at", "source_type", "locator", "license", "redistribution", "content_hash")})
    value = {"format": "public-citation-registry-v1", "version": latest["version"], "nodes": nodes,
             "note": "Metadata export only. Curate source-level claims/edges separately; no athlete reviews exported."}
    atomic(output, json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    return {"path": str(output), "nodes": len(nodes)}


if __name__ == "__main__":
    raise SystemExit(main())
