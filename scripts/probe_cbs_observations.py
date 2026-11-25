"""Offline reproducible register from pinned synthetic fixtures, never an API."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from app.cbs_observations import register_observations


def main():
    folder = Path('tests/fixtures/cbs_returns')
    attempts = []
    for entry in json.loads((folder/'inputs.json').read_text()):
        raw = (folder/entry['filename']).read_bytes()
        if sha256(raw).hexdigest() != entry['raw_sha256']:
            raise ValueError('synthetic fixture digest mismatch')
        ctx = deepcopy(entry['context'])
        ctx['coverage'].update(evidence_ref='synthetic/request-log', mode='bounded_incremental')
        attempts.append(dict(raw=raw, context=ctx, outcome='received',
                             source_ref='synthetic/fixture/'+entry['filename']))
    expired = deepcopy(attempts[0])
    expired.update(raw=None, outcome='expired')
    expired['context']['observed_at'] = '2026-11-23T00:00:00Z'
    result = register_observations([*attempts, deepcopy(attempts[0]), expired])
    # Evidence still retains exact bytes in memory; report only hashes and sizes.
    for artifact in result['artifacts']:
        artifact['raw_byte_count'] = len(artifact.pop('raw_bytes'))
    print(json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
