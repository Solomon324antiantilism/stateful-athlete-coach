#!/usr/bin/env python3
"""Export only reviewed public source files, with no development Git history."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'stateful-athlete-coach/scripts'))
from package_skill import public_content, write_archive


def export(output):
    content = public_content(ROOT)
    if {'RELEASE_MANIFEST.json', '.gitattributes'} & content.keys():
        raise ValueError('release manifest and Git attributes are generated, not source inputs')
    # Preserve the reviewed bytes when a fresh public repository is initialized.
    content['.gitattributes'] = b'* -text\n'
    receipt = {
        'format': 'public-source-v1',
        'candidate': '1.0.0',
        'runtime_baseline': '78317ee777407d198ab0ede2583fc169a5afee27',
        'p6_status': 'hold',
        'real_pilot_runs': '0/6',
        'sha256': {name: hashlib.sha256(data).hexdigest() for name, data in content.items()},
    }
    content['RELEASE_MANIFEST.json'] = (json.dumps(receipt, indent=2, sort_keys=True) + '\n').encode('utf-8')
    return write_archive(content, output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    print(json.dumps(export(parser.parse_args().output), indent=2))
