#!/usr/bin/env python3
"""Build a deterministic public skill ZIP, excluding all athlete/runtime state."""
import argparse
import hashlib
import json
import os
import stat
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def public_content(root):
    """Read only canonical manifest entries; links are not release inputs."""
    root = Path(root).resolve()
    manifest = root / 'PUBLIC_FILES.json'
    if manifest.is_symlink() or getattr(manifest.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError('linked public manifest')
    specification = json.loads(manifest.read_text(encoding='utf-8'))
    if set(specification) != {'schema_version', 'files'} or specification['schema_version'] != 1:
        raise ValueError('unsupported public manifest')
    names = specification['files']
    if not isinstance(names, list) or not names:
        raise ValueError('public files must be a nonempty list')
    content, seen = {}, set()
    for name in names:
        if (not isinstance(name, str) or not name or '\\' in name or ':' in name
                or any(part in ('', '.', '..') for part in name.split('/'))
                or any(ord(char) < 32 for char in name)):
            raise ValueError('noncanonical public path')
        if name.casefold() in seen:
            raise ValueError('duplicate public path')
        seen.add(name.casefold())
        path = root
        for part in name.split('/'):
            path = path / part
            attributes = path.lstat()
            if path.is_symlink() or getattr(attributes, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError('linked public artifact')
        if not path.resolve().is_relative_to(root) or not path.is_file():
            raise ValueError('public artifact must be a regular file within root')
        content[name] = path.read_bytes()
    return dict(sorted(content.items()))


def write_archive(content, output, prefix=''):
    """Publish already validated bytes atomically in a deterministic layout."""
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=output.parent, prefix='.public-', suffix='.zip')
    os.close(descriptor)
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted(content.items()):
                info = zipfile.ZipInfo(prefix + name, (2026, 10, 22, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, data)
        os.replace(temporary, output)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return {"path": str(output), "files": len(content), "sha256": hashlib.sha256(output.read_bytes()).hexdigest()}


def package(output):
    return write_archive(public_content(ROOT), output, 'stateful-athlete-coach/')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    print(json.dumps(package(parser.parse_args().output), indent=2))
