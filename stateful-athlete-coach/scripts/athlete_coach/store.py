"""SQLite is the canonical store; Markdown/JSONL are checked projections."""
import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from urllib.parse import quote
from .schema import validate


class Conflict(ValueError):
    pass


def dumps(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(dumps(value).encode()).hexdigest()


def filename_id(value):
    name = quote(value, safe="-_.")
    while name.endswith("."):
        name = name[:-1] + "%2E"
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    return "_" + name if name.split(".")[0].upper() in reserved else name


def atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    for attempt in range(4):
        try:
            os.replace(tmp, path)
            break
        except PermissionError:
            # Windows scanners can briefly hold destination handles. Bounded
            # retry of the same atomic replacement, never a copy/delete fallback.
            if os.name != "nt" or attempt == 3:
                raise
            time.sleep(0.025 * (attempt + 1))


DDL = """
CREATE TABLE IF NOT EXISTS objects (
 kind TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL,
 body TEXT NOT NULL, PRIMARY KEY(kind,id,version));
CREATE TABLE IF NOT EXISTS heads (
 kind TEXT PRIMARY KEY, id TEXT NOT NULL, version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS events (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT NOT NULL UNIQUE,
 session_id TEXT NOT NULL, at TEXT NOT NULL, action TEXT NOT NULL,
 body TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS requests (
 id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS records (
 id TEXT PRIMARY KEY, provider TEXT NOT NULL, external_id TEXT NOT NULL,
 occurred_at TEXT NOT NULL, day TEXT NOT NULL, body TEXT NOT NULL,
 fingerprint TEXT NOT NULL, UNIQUE(provider,external_id));
CREATE INDEX IF NOT EXISTS records_day ON records(day);
CREATE INDEX IF NOT EXISTS records_time ON records(occurred_at);
CREATE TABLE IF NOT EXISTS references_store (
 key TEXT PRIMARY KEY, id TEXT NOT NULL, version INTEGER NOT NULL,
 namespace TEXT NOT NULL, content_hash TEXT NOT NULL, body TEXT NOT NULL,
 UNIQUE(namespace,id,version));
CREATE INDEX IF NOT EXISTS reference_hash ON references_store(namespace,content_hash);
CREATE VIRTUAL TABLE IF NOT EXISTS reference_search USING fts5(key UNINDEXED, text);
CREATE TABLE IF NOT EXISTS reference_status (
 key TEXT PRIMARY KEY, status TEXT NOT NULL, review_id TEXT);
CREATE TABLE IF NOT EXISTS relations (id TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reports (
 id TEXT PRIMARY KEY, kind TEXT NOT NULL, body TEXT NOT NULL,
 markdown TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS research (id TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS projection_files (name TEXT PRIMARY KEY, hash TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS registry_safety_lookup ON objects(kind,id,json_extract(body,'$.change_type'),version);
"""


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        # Explicit private workspace required; never put athlete data in the skill.
        skill = Path(__file__).resolve().parents[2]
        if self.root == skill or skill in self.root.parents:
            raise Conflict("athlete workspace must be outside the distributable skill")
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.root / "state.sqlite3", timeout=10, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        if self.db.execute("PRAGMA user_version").fetchone()[0] not in (0, 1):
            self.db.close()
            raise Conflict("unsupported database version; explicit migration required")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript(DDL)
        self.db.execute("PRAGMA user_version=1")
        for table in ("objects", "events", "requests", "records", "references_store", "relations", "reports", "research"):
            for action in ("UPDATE", "DELETE"):
                self.db.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{action} "
                                f"BEFORE {action} ON {table} BEGIN "
                                "SELECT RAISE(ABORT, 'immutable history'); END")

    def close(self):
        self.db.close()

    def head(self, kind):
        row = self.db.execute("SELECT o.body FROM heads h JOIN objects o "
                              "ON o.kind=h.kind AND o.id=h.id AND o.version=h.version "
                              "WHERE h.kind=?", (kind,)).fetchone()
        return json.loads(row[0]) if row else None

    def get(self, kind, ident, version=None):
        if version is None:
            row = self.db.execute("SELECT body FROM objects WHERE kind=? AND id=? "
                                  "ORDER BY version DESC LIMIT 1", (kind, ident)).fetchone()
        else:
            row = self.db.execute("SELECT body FROM objects WHERE kind=? AND id=? AND version=?",
                                  (kind, ident, version)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, kind, body, current=True):
        if kind in ("soul", "data", "model", "plan", "decision", "assessment", 'activity', 'correction', 'measurement_selection', 'knowledge_package', 'knowledge_relation_review', 'research_question', 'research_round', 'research_policy', 'reflection', 'model_change', 'model_confirmation'):
            validate(body, kind + "_state")
        self.db.execute("INSERT INTO objects VALUES (?,?,?,?)",
                        (kind, body["id"], body["version"], dumps(body)))
        if current:
            self.db.execute("INSERT INTO heads VALUES (?,?,?) ON CONFLICT(kind) "
                            "DO UPDATE SET id=excluded.id,version=excluded.version",
                            (kind, body["id"], body["version"]))

    def event_count(self):
        return self.db.execute("SELECT COALESCE(MAX(seq),0) FROM events").fetchone()[0]

    def event(self, envelope, result):
        last = self.db.execute("SELECT hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        previous = last[0] if last else "0" * 64
        event = {**envelope, "result": result, "prev_hash": previous}
        validate(event, "event")
        checksum = digest(event)
        self.db.execute("INSERT INTO events(request_id,session_id,at,action,body,prev_hash,hash) "
                        "VALUES (?,?,?,?,?,?,?)", (envelope["request_id"], envelope["session_id"],
                        envelope["at"], envelope["action"], dumps(event), previous, checksum))

    def manifest(self):
        path = self.root / "state-index.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def check_projection(self, full=False):
        manifest = self.manifest()
        if self.event_count() == 0:
            return
        if not manifest or manifest["event_seq"] != self.event_count():
            raise Conflict("projection incomplete; run repair before reading or writing")
        targets = dict(manifest["files"])
        if full:
            targets.update({row[0]: row[1] for row in self.db.execute("SELECT name,hash FROM projection_files")})
        for name, expected in targets.items():
            path = self.root / name
            if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise Conflict(f"projection drift: {name}; import new facts via workflows or repair")
        log = self.root / "decision/plan_changes.jsonl"
        if (log.stat().st_size if log.exists() else 0) != manifest.get("plan_log_size", 0):
            raise Conflict("plan change log size drift; audit before recovery")
        if full and log.exists():
            expected = self.db.execute("SELECT seq,body FROM events WHERE action IN "
                "('plan_phase','adjust_session','log_training','review_phase','link_execution','set_execution_outcome') ORDER BY seq")
            with log.open(encoding="utf-8") as stream:
                for row in expected:
                    line = stream.readline()
                    if not line or json.loads(line) != {"seq": row[0], "event": json.loads(row[1])}:
                        raise Conflict("plan change log content drift")
                if stream.readline():
                    raise Conflict("unexpected plan change log entries")

    def project(self):
        """Called under BEGIN IMMEDIATE after canonical commit, including recovery.

        Manifest is the final commit marker. Consumers must validate it. An OS
        crash can leave mixed projections, never an apparently valid new bundle.
        Historical projections are written once and verified on later audits.
        """
        previous = self.manifest() or {"files": {}, "event_seq": 0}
        files = {}

        def write(name, content, immutable=False):
            path = self.root / name
            encoded = content.encode("utf-8")
            checksum = hashlib.sha256(encoded).hexdigest()
            if immutable:
                self.db.execute("INSERT INTO projection_files VALUES (?,?) ON CONFLICT(name) DO NOTHING", (name, checksum))
            if path.exists() and path.read_bytes() == encoded:
                if not immutable:
                    files[name] = checksum
                return
            if immutable and path.exists():
                raise Conflict(f"immutable projection was modified: {name}")
            atomic(path, content)
            if not immutable:
                files[name] = checksum

        for kind, filename in (("soul", "soul.md"), ("data", "data.md"),
                               ("model", "athlete_model.md"), ("plan", "active_plan.md")):
            body = self.head(kind)
            if body:
                write(filename, render(kind, body))
        for row in self.db.execute("SELECT seq,body,hash FROM events WHERE seq>? ORDER BY seq",
                                   (previous["event_seq"],)):
            event = json.loads(row["body"])
            write(f"decision/events/{row['seq']:08d}.json", dumps({**event, "hash": row["hash"]}) + "\n", True)
            if "decision" in event["payload"]:
                dec = event["payload"]["decision"]
                saved = self.get('decision', dec['id'], 1)
                if saved and saved.get('evidence_contract') == 2:
                    dec = saved
                write(f"decision/{filename_id(dec['id'])}.json", dumps(dec) + "\n", True)
            if event["action"] == "log_training":
                record = self.db.execute("SELECT body FROM records WHERE id=?",
                                         (event["result"]["record_id"],)).fetchone()
                write(f"records/{filename_id(event['result']['record_id'])}.json", record[0] + "\n", True)
            if event['action'] in ('create_model_change','approve_model_change','review_model_change'):
                ident, version = event['result']['proposal_id'], event['result']['version']
                write(f"model_changes/{filename_id(ident)}/{version}.json", dumps(self.get('model_change', ident, version)) + '\n', True)
                for link in event['result'].get('revoked_confirmations',[]):
                    write(f"model_confirmations/{filename_id(link['id'])}/{link['version']}.json",
                          dumps(self.get('model_confirmation',link['id'],link['version']))+'\n',True)
            if event['action'] in ('confirm_model_change','approve_model_change','revoke_model_confirmation'):
                ident = event['result']['confirmation_id']
                version = event['result'].get('confirmation_version',event['result']['version'])
                write(f"model_confirmations/{filename_id(ident)}/{version}.json", dumps(self.get('model_confirmation',ident,version))+'\n',True)
            if event['action'] in ('create_reflection', 'review_reflection'):
                ident, version = event['result']['reflection_id'], event['result']['version']
                body = self.get('reflection', ident, version)
                write(f"reflections/{filename_id(ident)}/{version}.json", dumps(body) + '\n', True)
            if event["action"] in ("review_week", "correct_report"):
                ident = event["result"].get("report_id") or event["result"]["correction_id"]
                report = self.db.execute("SELECT markdown FROM reports WHERE id=?", (ident,)).fetchone()
                write(f"reports/weekly/{filename_id(ident)}.md", report[0], True)
        # Append new plan events, with crash-safe deduplication via seq watermark.
        log = self.root / "decision/plan_changes.jsonl"
        last_seq = previous.get("plan_log_seq", 0)
        committed_size = previous.get("plan_log_size", 0)
        if log.exists() and log.stat().st_size < committed_size:
            raise Conflict("committed plan history was truncated")
        if log.exists() and log.stat().st_size > committed_size:
            # Only an interrupted publication tail is examined; no full-history
            # scan on the daily path. Preserve complete canonical entries.
            with log.open("rb") as stream:
                stream.seek(committed_size)
                tail = stream.read()
            if not tail.endswith(b"\n"):
                complete = tail.rfind(b"\n") + 1
                atomic(log.with_suffix(".partial-recovery.txt"), tail[complete:].decode("utf-8", errors="replace"))
                with log.open("r+b") as stream:
                    stream.truncate(committed_size + complete)
                tail = tail[:complete]
            lines = tail.decode("utf-8").splitlines()
            for line in lines:
                item = json.loads(line)
                expected = self.db.execute("SELECT body FROM events WHERE seq=?", (item["seq"],)).fetchone()
                if not expected or json.loads(expected[0]) != item["event"] or item["seq"] <= last_seq:
                    raise Conflict("plan change projection modified")
                last_seq = item["seq"]
        rows = self.db.execute("SELECT seq,body FROM events WHERE seq>? AND action IN "
                               "('plan_phase','adjust_session','log_training','review_phase','link_execution','set_execution_outcome') ORDER BY seq",
                               (last_seq,)).fetchall()
        if rows:
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("a", encoding="utf-8", newline="\n") as stream:
                for row in rows:
                    stream.write(dumps({"seq": row[0], "event": json.loads(row[1])}) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            last_seq = rows[-1][0]
        heads = {row[0]: {"id": row[1], "version": row[2]}
                 for row in self.db.execute("SELECT kind,id,version FROM heads")}
        atomic(self.root / "state-index.json", dumps({"schema_version": 1,
               "event_seq": self.event_count(), "heads": heads, "files": files,
               "plan_log_seq": last_seq, "plan_log_size": log.stat().st_size if log.exists() else 0}) + "\n")


def render(kind, body):
    titles = {"soul": "Soul", "data": "Current Data", "model": "Athlete Model", "plan": "Active Plan"}
    lines = [f"# {titles[kind]}", "", f"Version: {body['version']}", "",
             "Current projection of state.sqlite3. Change through audited commands.", ""]
    if kind == "plan":
        lines += [f"Phase: {body['phase']} ({body['starts']} — {body['ends']})", "",
                  f"Model: {body['model_id']}@{body['model_version']}", ""]
        for item in body["sessions"]:
            from .execution import session_view
            view = session_view(item)
            lines += [f"## {item['date']} · {item['title']} · {item['status']}", "",
                      f"Purpose: {item['stimulus']}", f"Priority: {item['priority']}",
                      f"Effective: {item['prescription']}", f"Original: {item['original']['prescription']}",
                      f"Schedule: {view['schedule_status']}; Execution: {view['execution_outcome']} ({view['outcome_source']})", ""]
    # Structured rendering preserves all fields without inventing prose summaries.
    lines += ["## Complete current state", "", "```json", json.dumps(body, ensure_ascii=False, indent=2), "```", ""]
    return "\n".join(lines)
