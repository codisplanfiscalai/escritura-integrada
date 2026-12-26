"""Triagem local dos campos de identificação 1100/1500, sem apurar saldos."""
import argparse
import io
import json
import re
from pathlib import Path

MAX_BYTES = 32 * 1024 * 1024
MAX_LINE_BYTES = 64 * 1024
MAX_REPORTED_ISSUES = 1000
REGISTERS = {b'1100', b'1500'}


def inspect(data):
    result = {'mode': 'identity_only', 'official_validation': False,
              'receipt_verified': False, 'balance_verified': False,
              'examined': {'1100': 0, '1500': 0}, 'issue_count': 0, 'issues': []}
    first_by_key = {}
    for line, raw in enumerate(io.BytesIO(data), 1):
        if line == 1:
            raw = raw.removeprefix(b'\xef\xbb\xbf')
        raw = raw.removesuffix(b'\n').removesuffix(b'\r')
        candidate = raw.lstrip(b' \t')
        if candidate[1:5] not in REGISTERS or not candidate.startswith(b'|'):
            continue
        if len(candidate) > 5 and candidate[5:6] != b'|':
            continue
        reg = candidate[1:5].decode('ascii')
        result['examined'][reg] += 1

        def issue(code, first=None):
            result['issue_count'] += 1
            if len(result['issues']) >= MAX_REPORTED_ISSUES:
                return
            item = {'line': line, 'record': reg, 'code': code}
            if first is not None:
                item['first_line'] = first
            result['issues'].append(item)

        # Exactly 18 fields, including REG and SLD_CRED_FIM.
        if len(raw) > MAX_LINE_BYTES or raw != candidate or not raw.endswith(b'|'):
            issue('RECORD_FORMAT')
            continue
        values = raw[1:-1].split(b'|')
        if len(values) != 18:
            issue('FIELD_COUNT')
            continue
        _, pa, origin, predecessor, code = values[:5]
        valid = True
        if not re.fullmatch(rb'(0[1-9]|1[0-2])[0-9]{4}', pa) or pa[2:] == b'0000':
            issue('INVALID_ORIGINAL_PERIOD')
            valid = False
        if not re.fullmatch(rb'[0-9]{3}', code):
            issue('INVALID_CREDIT_CODE_FORMAT')
            valid = False
        if origin == b'01':
            if predecessor:
                issue('OWN_CREDIT_WITH_PREDECESSOR')
                valid = False
        elif origin == b'02':
            if not re.fullmatch(rb'[0-9]{14}', predecessor):
                issue('SUCCESSION_REQUIRES_PREDECESSOR_FORMAT')
                valid = False
        else:
            issue('UNKNOWN_CREDIT_ORIGIN')
            valid = False
        if valid:
            # A predecessor, REG and original PA are part of the identity.
            key = (reg, pa, origin, predecessor, code)
            if key in first_by_key:
                issue('REPEATED_IDENTITY_IN_SAME_TXT', first_by_key[key])
            else:
                first_by_key[key] = line
    result['issues_truncated'] = result['issue_count'] > len(result['issues'])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('txt', type=Path, help='TXT textual exportado de uma única escrituração')
    args = parser.parse_args()
    try:
        with args.txt.open('rb') as source:
            data = source.read(MAX_BYTES + 1)
    except OSError:
        print(json.dumps({'error': 'SOURCE_NOT_READABLE'}))
        return 2
    if len(data) > MAX_BYTES:
        print(json.dumps({'error': 'SOURCE_TOO_LARGE'}))
        return 2
    result = inspect(data)
    print(json.dumps(result, ensure_ascii=False))
    if not any(result['examined'].values()):
        return 2
    return 1 if result['issue_count'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
