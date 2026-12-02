"""Bounded private polling with in-app notifications; never a repair authorization."""
from __future__ import annotations
import json
import secrets
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from .contracts import Context, Fault, canonical, fingerprint
from .engine import Engine, validate


class Monitors:
    def __init__(self, engine): self.engine, self.store = engine, engine.store

    def create(self, context, operation_id, arguments, interval_seconds, timezone, condition, title):
        operation = self.engine.host.manifest.operation(operation_id)
        self.engine.check(context, operation, arguments)
        if operation.mode != 'read' or operation.effects:
            raise Fault('monitor_read_only', 'Monitoramento aceita apenas consultas sem efeitos.', 422)
        validate(operation.input_schema, arguments)
        if not isinstance(interval_seconds, int) or isinstance(interval_seconds, bool) or not 60 <= interval_seconds <= 604800:
            raise Fault('monitor_interval', 'Use um intervalo de um minuto a sete dias.', 422)
        try: ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError, TypeError): raise Fault('monitor_timezone', 'Fuso horário inválido.', 422) from None
        if (not isinstance(condition, dict) or set(condition) != {'path', 'operator', 'value'}
                or condition['operator'] not in {'gt', 'lt', 'eq', 'present'}
                or not isinstance(condition['path'], list) or not 1 <= len(condition['path']) <= 8
                or any(not isinstance(k, str) or not 1 <= len(k) <= 80 for k in condition['path'])
                or not isinstance(condition['value'], (str, int, float, bool)) or len(str(condition['value'])) > 200):
            raise Fault('monitor_condition', 'Condição de alerta inválida.', 422)
        if not isinstance(title, str) or not 3 <= len(title) <= 160:
            raise Fault('monitor_title', 'Informe uma descrição de até 160 caracteres.', 422)
        if len(self.store.list(context, 'monitor', limit=200)) >= 50:
            raise Fault('monitor_limit', 'Limite de 50 acompanhamentos por contexto.', 409)
        return self.store.create(context, 'monitor', {'conversation': self.engine.conversation(context)['id'],
            'title': title, 'operation': operation_id, 'arguments': arguments, 'interval_seconds': interval_seconds,
            'timezone': timezone, 'condition': condition, 'last_check': None, 'next_check': time.time(),
            'last_error': None, 'notification': None, 'checks': 0, 'channel': 'in_app', 'recipient': 'self',
            'muted': False, 'auto_repair': False}, status='active',
            private={'context': context.data(), 'binding': self.engine.host.binding()})

    def control(self, context, ident, revision, action):
        row = self.engine.get(context, 'monitor', ident)
        self.engine.check(context, self.engine.host.manifest.operation(row['operation']), row['arguments'])
        if action not in {'pause', 'resume', 'close', 'mute', 'unmute'}:
            raise Fault('monitor_action', 'Ação de monitoramento inválida.', 422)
        def update(body, private, status):
            if status == 'closed': raise Fault('monitor_closed', 'Acompanhamento encerrado.')
            if action in {'mute', 'unmute'}: body['muted'] = action == 'mute'
            if action == 'resume':
                body['next_check'] = time.time()
                private.update(context=context.data(), binding=self.engine.host.binding())
            return {'pause': 'paused', 'resume': 'active', 'close': 'closed'}.get(action, status)
        return self.store.change(context, 'monitor', ident, revision, update)

    @staticmethod
    def _condition(result, condition):
        value = result
        for key in condition['path']:
            if not isinstance(value, dict) or key not in value:
                raise Fault('monitor_field_missing', 'A consulta não retornou o campo acompanhado.')
            value = value[key]
        if isinstance(value, (list, dict)): value = len(value)
        op, expected = condition['operator'], condition['value']
        if op == 'present': return bool(value), value
        if op == 'eq': return value == expected, value
        if not isinstance(value, (int, float)) or not isinstance(expected, (int, float)):
            raise Fault('monitor_field_type', 'A condição numérica não corresponde à consulta.')
        return (value > expected if op == 'gt' else value < expected), value

    @staticmethod
    def run_one(store, resolve_host):
        clock, lease = time.time(), secrets.token_urlsafe(24)
        with store.transaction() as conn:
            row = conn.execute("""SELECT * FROM objects WHERE kind='monitor' AND state='active'
                AND json_extract(body,'$.next_check')<=? AND (lease_until IS NULL OR lease_until<?)
                ORDER BY updated_at LIMIT 1""", (clock, clock)).fetchone()
            if not row: return False
            conn.execute('UPDATE objects SET lease=?,lease_until=? WHERE id=?', (lease, clock+90, row['id']))
            job, private = store.view(row), json.loads(row['private'])
        context = Context(**private['context'])
        error, triggered, value = None, False, None
        try:
            host = resolve_host(private['binding'])
            engine = Engine(store, host)
            operation = host.manifest.operation(job['operation'])
            engine.check(context, operation, job['arguments'])
            if operation.mode != 'read' or operation.effects:
                raise Fault('monitor_read_only', 'A operação deixou de ser uma consulta sem efeitos.')
            preview = host.prepare(context, operation, job['arguments'])
            # Unique execution ID for each check; adapters still enforce native ACL.
            result = host.execute_atomically(context, operation, job['arguments'],
                fingerprint([job['id'], lease])[:32], preview, None)
            validate(operation.output_schema, result)
            triggered, value = Monitors._condition(result, job['condition'])
            engine.check(context, operation, job['arguments'])
        except Fault as exc: error = {'code': exc.code, 'detail': exc.detail}
        except Exception: error = {'code': 'monitor_unavailable', 'detail': 'Consulta indisponível. Retome após verificar a sessão e o módulo nativo.'}
        # Recheck private control after native work; a concurrent pause/mute wins.
        with store.transaction() as conn:
            current = store.owned(conn, context, 'monitor', job['id'])
            if current['lease'] != lease: return True
            body = json.loads(current['body'])
            body.update(last_check=clock, next_check=clock+body['interval_seconds'], last_error=error, checks=body['checks']+1)
            if current['state'] == 'active' and not body['muted'] and triggered and not error:
                import uuid
                notification = conn.execute("SELECT * FROM objects WHERE scope=? AND owner=? AND kind='notification' AND dedupe=?",
                    (context.scope, context.owner, job['id'])).fetchone()
                content = {'conversation': body['conversation'], 'operation': body['operation'], 'monitor': job['id'],
                    'title': body['title'], 'value': value, 'last_check': clock,
                    'recommendation': 'Confira a pendência no módulo nativo. Qualquer correção exige uma proposta e aprovação próprias.',
                    'channel': 'in_app', 'recipient': 'self', 'auto_repair': False}
                if notification:
                    conn.execute("UPDATE objects SET body=?,state='open',revision=revision+1,updated_at=? WHERE id=?",
                        (canonical(content), clock, notification['id']))
                    body['notification'] = notification['id']
                else:
                    ident = str(uuid.uuid4())
                    conn.execute("INSERT INTO objects(id,kind,owner,scope,body,state,created_at,updated_at,dedupe) VALUES(?,'notification',?,?,?,'open',?,?,?)",
                        (ident, context.owner, context.scope, canonical(content), clock, clock, job['id']))
                    body['notification'] = ident
            elif not triggered and not error and body.get('notification'):
                conn.execute("UPDATE objects SET state='resolved',revision=revision+1,updated_at=? WHERE id=? AND owner=? AND scope=?",
                    (clock, body['notification'], context.owner, context.scope))
            conn.execute('UPDATE objects SET body=?,lease=NULL,lease_until=NULL,revision=revision+1,updated_at=? WHERE id=?',
                (canonical(body), clock, job['id']))
        return True
