"""Reproduce offline CBS comparison from synthetic fixture paths only."""
import argparse
import hashlib
import json
from pathlib import Path
from app.cbs_returns import normalize_return, compare_returns


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixtures',type=Path,default=Path('tests/fixtures/cbs_returns'))
    args=parser.parse_args()
    envelopes=[]
    for item in json.loads((args.fixtures/'inputs.json').read_text()):
        raw=(args.fixtures/item['filename']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=item['raw_sha256']:
            raise ValueError('fixture digest mismatch')
        envelopes.append(normalize_return(raw,item['context']))
    local=json.loads((args.fixtures/'local.json').read_text())
    print(json.dumps(compare_returns(envelopes,local),indent=2,ensure_ascii=False))


if __name__=='__main__':main()
