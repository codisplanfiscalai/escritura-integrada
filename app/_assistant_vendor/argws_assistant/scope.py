"""Shared destination selection. A filter never authenticates or grants access.

The host resolves native names/records and authorizes the selected destination.
Conversation ownership remains tied to the original Context, not to these values.
"""
from dataclasses import dataclass
import re

from .contracts import Context, Fault, FrozenScope


@dataclass(frozen=True)
class ScopePolicy:
    fields: tuple[str, ...]
    free_value: str = 'all'

    def select(self, context: Context, requested=None, *, native=None):
        requested = {} if requested is None else requested
        native = {} if native is None else native
        if not isinstance(requested, dict) or set(requested)-set(self.fields):
            raise Fault('invalid_scope', 'O destino contém campos não admitidos pela operação.', 422)
        if set(native)-set(self.fields):
            raise ValueError('Native destination outside the declared policy')
        for source in (requested, native):
            if any(not isinstance(value, str) or not 1 <= len(value) <= 160 for value in source.values()):
                raise Fault('invalid_scope', 'Informe um destino válido.', 422)
        # Native identifiers must be resolved before comparing an explicit label
        # against fields derived from a record. Never silently replace the request.
        for key in requested.keys() & native.keys():
            if requested[key] != self.free_value and requested[key] != native[key]:
                raise Fault('scope_conflict', 'O destino pedido diverge do registro selecionado. Revise a prévia.', 422)
        return FrozenScope({key: requested.get(key, native.get(key, context.business.get(key, self.free_value)))
                            for key in self.fields})


MONTH_SCHEMA = {'type': 'string', 'pattern': r'^(19|20|21)[0-9]{2}-(0[1-9]|1[0-2])$'}


def month_range(start, end, *, limit=60):
    if any(not isinstance(value, str) or not re.fullmatch(MONTH_SCHEMA['pattern'], value) for value in (start, end)):
        raise Fault('invalid_period_range', 'Informe as competências no formato AAAA-MM.', 422)
    first, last = (int(value[:4])*12+int(value[5:])-1 for value in (start, end))
    if first > last or last-first >= limit:
        raise Fault('invalid_period_range', f'Informe um intervalo crescente de até {limit} competências.', 422)
    return tuple(f'{value//12:04d}-{value%12+1:02d}' for value in range(first, last+1))


def select_months(active, requested=None, *, limit=60):
    """Explicit month/range wins; a free navigation year defaults to its 12 months."""
    requested = {} if requested is None else requested
    if not isinstance(requested, dict) or set(requested)-{'year', 'period', 'start', 'end'}:
        raise Fault('invalid_period_range', 'Seleção de competências inválida.', 422)
    if 'year' in requested:
        year = requested['year']
        if len(requested) != 1 or not isinstance(year, str) or not re.fullmatch(r'(19|20|21)[0-9]{2}', year):
            raise Fault('invalid_period_range', 'Informe um único exercício de quatro dígitos.', 422)
        return month_range(year+'-01', year+'-12', limit=limit)
    if 'period' in requested and ('start' in requested or 'end' in requested):
        raise Fault('invalid_period_range', 'Use uma competência ou um intervalo.', 422)
    if ('start' in requested) != ('end' in requested):
        raise Fault('invalid_period_range', 'Informe o início e o fim do intervalo.', 422)
    if 'period' in requested:
        start = end = requested['period']
    elif 'start' in requested:
        start, end = requested['start'], requested['end']
    elif isinstance(active, str) and re.fullmatch(r'(19|20|21)[0-9]{2}-free', active):
        start, end = active[:4]+'-01', active[:4]+'-12'
    else:
        start = end = active
    return month_range(start, end, limit=limit)
