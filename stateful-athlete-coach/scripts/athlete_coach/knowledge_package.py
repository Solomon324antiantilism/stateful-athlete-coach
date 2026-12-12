"""Portable public curation, never automatic extraction from athlete state."""
from .schema import ID, POS, TEXT, TEXTS, TIME, STAMP, DEFS, arr, enum, obj, ref, validate, ValidationError
from .store import digest, dumps
from .reference_intake import metadata_digest
from .practice import validate_practice

REVIEW = obj(dict(reviewer=TEXT, reviewed_at=TIME, decision=enum('approved'),
    reading_state=enum('abstract','excerpt','full_text'), reading_scope=TEXT,
    permission_basis=TEXT, rationale=TEXT, uncertainty=TEXTS,
    public_content={'type':'boolean', 'const':True}))
MANIFEST = obj(dict(id=ID, version=POS,
    nodes=arr(obj(dict(node=ref('node'), review=REVIEW)), 1),
    relations=arr(obj(dict(relation=ref('relation'), review=REVIEW)))))
PACKAGE = obj(dict(format=enum('public-knowledge-package-v1'), manifest=MANIFEST,
    content_hash={'type':'string', 'pattern':'^[a-f0-9]{64}$'}))
DEFS['knowledge_package_state'] = obj(dict(id=ID, version=POS, package=PACKAGE,
    node_keys=TEXTS, status=enum('pending_review'), **STAMP))
DEFS['knowledge_relation_review_state'] = obj(dict(id=ID, version=POS, package_id=ID,
    package_version=POS, relation_id=ID, disposition=enum('accepted','rejected'), reason=TEXT,
    decision_id=ID, **STAMP))


def ordered_nodes(manifest):
    """Resolve source dependencies without changing the signed manifest order."""
    pending = {f"{i['node']['namespace']}:{i['node']['id']}@{i['node']['version']}":i['node'] for i in manifest['nodes']}
    result, done = [], set()
    while pending:
        ready = [key for key,node in pending.items()
                 if {link['key'] for link in node.get('source_links', [])} <= done
                 and (node['version'] == 1 or f"{node['namespace']}:{node['id']}@{node['version']-1}" not in pending)]
        if not ready:
            raise ValidationError('cyclic or missing source lineage in package')
        for key in ready:
            result.append(pending.pop(key))
            done.add(key)
    return result


def prepare(manifest):
    validate(manifest, MANIFEST)
    if len(dumps(manifest).encode('utf-8')) > 1_500_000 or len(manifest['nodes']) > 100 or len(manifest['relations']) > 300:
        raise ValidationError('knowledge package exceeds size limits')
    keys = {}
    for item in manifest['nodes']:
        node = item['node']
        validate_practice(node)
        key = f"{node['namespace']}:{node['id']}@{node['version']}"
        if node['namespace'] != 'public' or node['redistribution'] != 'permitted':
            raise ValidationError('knowledge content requires explicit public distribution permission')
        if key in keys:
            raise ValidationError('duplicate knowledge node')
        if node.get('intake', {}).get('hash_basis') == 'metadata' and node['content_hash'] != metadata_digest(node):
            raise ValidationError('metadata content hash mismatch')
        keys[key] = node
    ids = set()
    for node in keys.values():
        for link in node.get('source_links', []):
            if link['key'] not in keys:
                raise ValidationError('public source lineage must remain inside package')
    ordered_nodes(manifest)
    for item in manifest['relations']:
        relation = item['relation']
        if relation['id'] in ids or not {relation['origin'], relation['target']} <= keys.keys():
            raise ValidationError('duplicate relation or endpoint outside package')
        ids.add(relation['id'])
        for evidence in relation['evidence']:
            if not evidence['id'].startswith('ref:') or evidence['id'][4:] not in keys:
                raise ValidationError('public relation evidence must reference package nodes')
            key = evidence['id'][4:]
            binding = dict(kind='reference', object_id=key, version=keys[key]['version'], content_hash=digest(keys[key]))
            if 'binding' in evidence and evidence['binding'] != binding:
                raise ValidationError('package evidence binding mismatch')
    return dict(format='public-knowledge-package-v1', manifest=manifest, content_hash=digest(manifest))
