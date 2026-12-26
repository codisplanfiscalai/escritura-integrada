"""Versioned embedded SDK. Identity is supplied by a native, authenticated host."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
import hashlib
import json
import re
from typing import Any, Protocol


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def fingerprint(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class Fault(Exception):
    def __init__(self, code: str, detail: str, status: int = 409):
        self.code, self.detail, self.status = code, detail, status
        super().__init__(detail)


class FrozenScope(dict):
    """JSON-compatible immutable snapshot of the native business context."""
    def _immutable(self, *args, **kwargs):
        raise TypeError('Native context is immutable')
    __setitem__ = __delitem__ = clear = pop = popitem = setdefault = update = __ior__ = _immutable
    def __deepcopy__(self, memo): return self


@dataclass(frozen=True)
class Context:
    application: str
    installation: str
    principal: str
    business: dict[str, str]
    role_revision: str
    principal_kind: str = 'user'

    def __post_init__(self):
        if (not re.fullmatch(r'[a-z][a-z0-9_-]{1,63}', self.application)
                or not all(isinstance(x, str) and 0 < len(x) <= 160 for x in
                           (self.installation, self.principal, self.principal_kind, self.role_revision))
                or not self.business or len(self.business) > 16
                or any(not re.fullmatch(r'[a-z][a-z0-9_]{0,47}', k)
                       or not isinstance(v, str) or not 0 < len(v) <= 160 for k, v in self.business.items())):
            raise Fault('context_missing', 'Identidade e contexto nativos completos são obrigatórios.', 403)
        object.__setattr__(self, 'business', FrozenScope(sorted(self.business.items())))

    @property
    def owner(self) -> str:
        return fingerprint([self.application, self.installation, self.principal_kind, self.principal])

    @property
    def scope(self) -> str:
        return fingerprint([self.owner, self.business])

    def data(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Operation:
    id: str
    module: str
    title: str
    description: str
    input_schema: dict
    output_schema: dict
    permissions: tuple[str, ...]
    context_fields: tuple[str, ...]
    risk: str
    effects: tuple[str, ...]
    mode: str = 'read'
    approval: str = 'none'
    preview: str = 'native'
    reversal: str = 'native_handoff'
    aliases: tuple[str, ...] = ()
    source: dict = field(default_factory=dict)
    idempotency: str = 'native_transaction'
    available: bool = True
    unavailable_reason: str = ''

    def __post_init__(self):
        if not re.fullmatch(r'[a-z][a-z0-9_.:-]{1,159}', self.id):
            raise ValueError('Invalid operation id')
        if self.mode not in {'read', 'write', 'prepare', 'artifact'}:
            raise ValueError('Invalid operation mode')
        if self.risk not in {'low', 'medium', 'high', 'external', 'irreversible'}:
            raise ValueError('Explicit risk required')
        if self.mode == 'write' and self.approval not in {'explicit', 'native_ritual'}:
            raise ValueError('Writes require explicit approval or the stricter native ritual')
        if self.mode == 'write' and (not self.effects or not self.permissions):
            raise ValueError('Write effects and native authorization must be declared')
        if self.idempotency not in {'native_transaction', 'native_key', 'manual_reconciliation', 'read_only'}:
            raise ValueError('Recovery semantics required')
        for schema in (self.input_schema, self.output_schema):
            if not isinstance(schema, dict):
                raise ValueError('Schemas required')
            def inspect(value):
                if isinstance(value, dict):
                    for key, item in value.items():
                        if key in {'$ref', '$dynamicRef', '$id'} and (not isinstance(item, str) or not item.startswith('#')):
                            raise ValueError('Remote schema references are forbidden')
                        inspect(item)
                elif isinstance(value, list):
                    for item in value:
                        inspect(item)
            inspect(schema)

    def public(self):
        return asdict(self)


@dataclass(frozen=True)
class Manifest:
    application: str
    product_version: str
    adapter_version: str
    operations: tuple[Operation, ...]
    events: tuple[dict, ...] = ()
    sources: tuple[dict, ...] = ()
    manifest_version: str = '2.0'
    core_minimum: str = '0.3.0'

    def __post_init__(self):
        ids = [op.id for op in self.operations]
        if len(ids) != len(set(ids)) or self.manifest_version != '2.0':
            raise ValueError('Duplicate operations or unsupported manifest version')

    def operation(self, ident: str) -> Operation:
        for operation in self.operations:
            if operation.id == ident and operation.available:
                return operation
        raise Fault('operation_unavailable', 'Operação não disponível neste adaptador.', 404)

    @property
    def digest(self):
        return fingerprint(asdict(self))


class Host(Protocol):
    """The Core has no database, shell, HTTP or credential access to the host.

    authorize must check live session, context and native permissions every time.
    execute_atomically persists its receipt with native effects, or implements the
    declared native idempotency key. A crashed external call must be reconciled,
    never blindly retried. These obligations are verified by host integration tests.
    """
    manifest: Manifest

    def binding(self) -> Any: ...
    def authorize(self, context: Context, operation: Operation | None, arguments: dict | None = None) -> Context: ...
    def prepare(self, context: Context, operation: Operation, arguments: dict) -> dict: ...
    def execute_atomically(self, context: Context, operation: Operation, arguments: dict,
                           execution_id: str, preview: dict, approval: dict) -> dict: ...
    def receipt(self, context: Context, execution_id: str) -> dict | None: ...
    def can_view(self, context: Context, operation_id: str | None) -> bool: ...
