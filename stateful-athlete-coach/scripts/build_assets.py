#!/usr/bin/env python3
"""Regenerate public schemas and example packets from the tested source definitions."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from scenario import START, decision, seed_nodes, soul
from athlete_coach.engine import PAYLOADS
from athlete_coach.schema import SCHEMA
from athlete_coach.store import atomic


def generate():
    init = decision('d-init')
    init['input_snapshot'] = dict(as_of=START, heads=dict(soul=None,data=None,model=None,plan=None),
                                  record_ids=[], references=[])
    artifacts = {
        "schemas/domain.schema.json": {**SCHEMA, "$defs": {**SCHEMA["$defs"], **{
            "command_" + k: v for k, v in PAYLOADS.items()}}},
        "knowledge/registry.json": {"schema_version": 1, "release": "seed-1",
            "status": "candidate_on_import", "nodes": seed_nodes()},
        "examples/initialize.json": {"request_id": "example-init", "session_id": "synthetic-example",
            "at": START, "action": "initialize", "payload": {"soul": soul(), "decision": init}},
    }
    for name, value in artifacts.items():
        atomic(ROOT / name, json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    return artifacts


if __name__ == "__main__":
    for path in generate():
        print(path)
