"""Identity of a prepared metadata-only source."""
from .store import digest


def metadata_digest(node):
    return digest({key: value for key, value in node.items()
                   if key not in ('content_hash', 'retrieved_at')})
