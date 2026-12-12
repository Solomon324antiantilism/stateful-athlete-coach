"""Bounded metadata-only discovery. No private athlete context reaches transport."""
import hashlib
import json
from time import monotonic
from uuid import uuid4
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .schema import ValidationError, timestamp
from .store import Conflict, digest


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValidationError("research redirects are disabled")


def transport(url, max_bytes, timeout=20):
    if not url.startswith("https://api.crossref.org/works?"):
        raise ValidationError("unapproved research endpoint")
    request = Request(url, headers={"User-Agent": "StatefulAthleteCoach/1.0 (metadata research)",
                                   "Accept": "application/json"})
    with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
        raw = response.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValidationError("response exceeds byte/token budget")
    return raw


def candidate(item, at):
    doi = item.get("DOI", "").strip().lower()
    if not doi or not item.get("title"):
        return None
    # Save only citation metadata, never publisher abstracts or full text.
    authors = [" ".join(filter(None, [a.get("given"), a.get("family")])) or a.get("name", "unknown")
               for a in item.get("author", [])] or ["unknown"]
    parts = item.get("published", {}).get("date-parts", [[None]])[0]
    published = "-".join(str(p) for p in parts if p is not None) or "unknown"
    title = str(item["title"][0])[:4000]
    metadata = {"doi": doi, "title": title, "authors": authors, "published": published}
    return {"id": "doi-" + hashlib.sha256(doi.encode()).hexdigest()[:20], "version": 1,
        "namespace": "public", "tags": ["source"], "layers": ["mechanisms"],
        "title": title, "url": "https://doi.org/" + doi, "authors": authors,
        "published": published, "retrieved_at": at, "source_type": "Crossref citation metadata",
        "population": ["unknown; requires source review"], "locator": "DOI metadata; no full text reviewed",
        "license": "Citation metadata only; source text rights must be checked separately",
        "redistribution": "metadata_only", "statement": "Discovered citation; no training claim extracted.",
        "statement_kind": "ai_extraction", "quality": "unreviewed", "applicability": "unknown",
        "uncertainty": ["Source content, population, methods, conflicts and retraction status need AI verification"],
        "content_hash": digest(metadata)}


def run(engine, research_id, session_id, at, fetch=transport, round_binding=None, clock=monotonic):
    row = engine.db.execute("SELECT body FROM research WHERE id=?", (research_id,)).fetchone()
    if not row:
        raise ValidationError("prepare research_reference first")
    job = json.loads(row[0])
    def command(action, payload, suffix):
        return engine.apply({"request_id": digest([research_id,suffix]), "session_id": session_id,
                             "at": at, "action": action, "payload": payload})
    if engine.store.get("research_attempt", research_id):
        raise Conflict("run already attempted; no automatic retry or duplicated network costs")
    # Each dispatcher must win the one-shot claim before it touches transport.
    start = {"research_id":research_id}
    if round_binding is not None:
        start['round_binding'] = round_binding
    command("start_research", start, uuid4().hex)
    attempt = engine.store.get('research_attempt',research_id)
    round_body = engine.research_round(attempt['round_binding']['round_id'])
    remaining = round_body['budget']['seconds'] - (timestamp(at)-timestamp(round_body['started_at'])).total_seconds()
    query = urlencode({"query": job["query"], "rows": job["max_results"],
        "filter": f"from-pub-date:{job['from_date']},until-pub-date:{job['to_date']}",
        "select": "DOI,title,author,published,type"})
    url = "https://api.crossref.org/works?" + query
    keys, logs, used_bytes, outcome = [], ["Local index searched before dispatch", "GET " + url], 0, "completed"
    # Conservative context budget: one UTF-8 byte counted as one token upper
    # estimate. No LLM requests are made by this adapter.
    ceiling = min(job["max_bytes"], job["token_budget"])
    started = clock()
    try:
        raw = transport(url,ceiling,timeout=min(20,remaining)) if fetch is transport else fetch(url,ceiling)
        if len(raw) > ceiling:
            raise ValidationError("response exceeds byte/token budget")
        used_bytes = len(raw)
        if clock()-started >= remaining:
            raise ValidationError('round time budget exceeded')
        items = json.loads(raw)["message"]["items"][:job["max_results"]]
        for index, item in enumerate(items):
            node = candidate(item, at)
            if node:
                latest = engine.db.execute("SELECT version,content_hash FROM references_store WHERE namespace=? AND id=? "
                                            "ORDER BY version DESC LIMIT 1", (node["namespace"], node["id"])).fetchone()
                if latest:
                    node["version"] = latest[0] if latest[1] == node["content_hash"] else latest[0] + 1
                result = command("import_reference", {"node": node}, f"candidate-{index}")
                keys.append(result["key"])
        logs.append("Stopped after one bounded metadata page; candidates require AI review")
    except Exception as exc:
        outcome = "budget_exhausted" if "budget" in str(exc) else "failed"
        logs.append(type(exc).__name__ + ": " + str(exc)[:500])
    completion = {"research_id": research_id, "outcome": outcome,
        "requests_used": 1, "bytes_used": used_bytes, "tokens_estimated": used_bytes,
        "candidate_keys": keys, "log": logs}
    completion['round_bytes'] = len(raw) if 'raw' in locals() else None
    return command("complete_research", completion, "finish")
