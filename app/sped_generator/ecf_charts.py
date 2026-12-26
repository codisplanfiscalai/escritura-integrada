"""Pinned public ECF chart excerpts, no account mapping or tax calculation."""
from datetime import date, datetime
from io import BytesIO
import json
from pathlib import Path

from .ecf_references import load_catalog, select_reference, verify_artifact_bytes
from ..core import digest

REVISION = 'ecf12-tables-2026-09-24'
CHARTS = ('L100B', 'L300B')
PATH = Path(__file__).resolve().parents[1] / 'data' / 'ecf-reference-charts.json'
CHART_SHA256 = '425bb8a5c723f40a5a8599529b3e6446f3dae0f62fb48715b275b263f058c5c8'
HEADERS = ('CÓDIGO', 'DESCRIÇÃO', 'DT_INI', 'DT_FIM', 'TIPO', 'CONTA SUPERIOR', 'NÍVEL', 'NATUREZA')


def extract_charts(raw):
    """The workbook must match the reviewed official bytes before it is opened."""
    from openpyxl import load_workbook
    reference = next(r for r in load_catalog()['revisions'] if r['id'] == REVISION)
    if not verify_artifact_bytes(raw, reference)['matches_pinned_reference']:
        raise ValueError('Arquivo diferente da revisão oficial fixada.')
    output = {'schema_version': 1, 'revision_id': REVISION, 'source_sha256': reference['sha256'],
              'columns': list(HEADERS), 'sheets': {}}
    wb = load_workbook(BytesIO(raw), read_only=True, data_only=False, keep_links=False)
    try:
        for name in CHARTS:
            ws = wb[name]
            if ws.max_row != reference['sheets'][name]['dimension_max_row'] or ws.max_column != 9:
                raise ValueError('Dimensão não conferida: ' + name)
            rows = ws.iter_rows(max_col=len(HEADERS))
            if tuple(c.value for c in next(rows)) != HEADERS:
                raise ValueError('Cabeçalho não conferido: ' + name)
            values = []
            for idx, cells in enumerate(rows, 2):
                if any(c.data_type in ('f','e') for c in cells):
                    raise ValueError('Célula de fórmula/erro no plano: ' + name)
                if any(c.value is not None for c in cells):
                    # JSON preserves source numeric/text values, including leading
                    # zeros in textual codes and the original date representation.
                    vals = [c.value for c in cells]
                    if any(v is not None and type(v) not in (str,int) for v in vals):
                        raise ValueError('Tipo de célula não conferido: ' + name)
                    values.append([idx, *vals])
            output['sheets'][name] = values
    finally:
        wb.close()
    return output


def _date(raw):
    if type(raw) not in (str,int) or len(str(raw)) != 8 or not str(raw).isascii() or not str(raw).isdigit():
        return None
    try:
        return datetime.strptime(str(raw), '%d%m%Y').date()
    except ValueError:
        return None


def review_chart(request, *, catalog=None, chart=None):
    result = {'schema_version': 1, 'status': 'unresolved', 'read_only': True,
              'generates_ecf': False, 'official_program_validated': False,
              'client_plan_materialized': False, 'rows': [], 'summary': {},
              'overlapping_codes': [], 'warnings': []}
    def warn(code, message):
        result['warnings'].append({'code': code, 'message': message, 'blocking_export': False})
    # The manifest reader already checks explicit revision, scope, dates and
    # duplicate fields. Keep an optional exact code filter separate.
    if not isinstance(request, dict):
        warn('INVALID_REQUEST', 'Seleção deve ser informada explicitamente.')
        return result
    request = dict(request)
    code = request.pop('code', None)
    selection = select_reference(request, catalog)
    result['manifest_selection'] = selection
    if selection['status'] != 'selected_manifest':
        return result
    if code is not None and (not isinstance(code, str) or not code or len(code)>100 or code != code.strip()):
        warn('INVALID_CODE_FILTER', 'Informe um único código textual, sem espaços externos.')
        return result
    sheet = request.get('sheet')
    if request.get('revision_id') != REVISION or sheet not in CHARTS:
        warn('CHART_NOT_MATERIALIZED', 'Somente as abas L100B e L300B desta revisão possuem linhas conferidas.')
        return result
    chart = json.loads(PATH.read_text(encoding='utf-8')) if chart is None else chart
    ref = selection['selected_reference']
    if (digest(chart) != CHART_SHA256 or chart.get('revision_id') != REVISION or chart.get('source_sha256') != ref['sha256']
            or chart.get('columns') != list(HEADERS) or set(chart.get('sheets',{})) != set(CHARTS)):
        warn('CHART_PROVENANCE_MISMATCH', 'A origem das linhas não corresponde à revisão selecionada.')
        return result
    rows = chart['sheets'][sheet]
    if len(rows) != ref['selected_sheet']['dimension_max_row']-1:
        warn('CHART_DIMENSION_MISMATCH', 'Quantidade de linhas diferente da aba conferida.')
        return result
    start, end = date.fromisoformat(request['start']), date.fromisoformat(request['end'])
    groups = {}
    for row in rows:
        idx, raw_code, desc, raw_start, raw_end, kind, parent, level, nature = row
        # Code keys are exact textual representations. No padding, stripping,
        # joining dotted/numeric codes or parent mapping is inferred.
        key = str(raw_code) if type(raw_code) in (str,int) else None
        if code is not None and key != code:
            continue
        first,last = _date(raw_start),_date(raw_end)
        if not key or first is None or last is None or first > last:
            status = 'invalid'
        elif last < start or first > end:
            status = 'outside'
        elif first <= start and last >= end:
            status = 'covers_interval'
        else:
            status = 'partial_interval'
        record = {'source_row': idx, 'code': key, 'source_cells': row[1:],
                  'valid_from': first.isoformat() if first else None,
                  'valid_until': last.isoformat() if last else None, 'interval_status': status}
        result['rows'].append(record)
        result['summary'][status] = result['summary'].get(status,0)+1
        if status in ('covers_interval','partial_interval'):
            groups.setdefault(key,[]).append((max(first,start),min(last,end),idx))
    for key, intervals in sorted(groups.items()):
        last_end = None
        for lo,hi,idx in sorted(intervals):
            if last_end is not None and lo <= last_end:
                result['overlapping_codes'].append(key)
                break
            last_end = hi if last_end is None else max(last_end,hi)
    if result['overlapping_codes']:
        warn('OVERLAPPING_CODE_VALIDITY', 'Existem códigos com períodos sobrepostos; não foi escolhida uma linha.')
    if code is not None and not result['rows']:
        warn('CODE_NOT_FOUND', 'Nenhuma linha com este código exato na aba selecionada.')
    if result['summary'].get('invalid'):
        warn('INVALID_ROW_VIGENCY', 'Existem linhas com código/data inválidos; nenhuma vigência foi presumida.')
    warn('NO_ACCOUNT_MAPPING', 'A vigência é apenas documental; não classifica contas, calcula tributos ou gera a ECF.')
    result.update(status='reviewed_reference_rows', revision_id=REVISION, sheet=sheet,
                  source_sha256=chart['source_sha256'], chart_sha256=digest(chart),
                  columns=list(HEADERS), interval={'start':start.isoformat(),'end':end.isoformat()})
    return result

def register_chart_routes(app):
    from fastapi import Request
    from fastapi.responses import Response
    from ..core import pack

    @app.get('/api/sped/ecf-reference-rows')
    def ecf_reference_rows(request: Request):
        query = {key: request.query_params.getlist(key) if len(request.query_params.getlist(key)) > 1
                 else request.query_params[key] for key in request.query_params}
        result = review_chart(query)
        return Response(pack(result) + '\n', media_type='application/json', headers={
            'Cache-Control': 'no-store', 'Content-Disposition': 'attachment; filename="ecf-plano-referencial-revisao.json"'})
