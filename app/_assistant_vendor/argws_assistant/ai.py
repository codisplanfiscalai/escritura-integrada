"""Installation-owned provider-independent configuration and bounded, stateless inference.

Provider keys never reach the browser. This module cannot execute host operations.
No connection, paid request or model download takes place at import/startup.
"""
from __future__ import annotations

import json
import re

from .contracts import Fault, canonical
from .vault import local_cipher
from .providers import DEFAULT_PROVIDER, installed_providers

DEFAULTS = {'revision': 0, 'enabled': False, 'provider': DEFAULT_PROVIDER, 'model': '',
            'max_output_tokens': 4096, 'allow_data': False, 'voice_enabled': False,
            'transcription_model': '', 'api_key': ''}
MODEL = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,255}$')


class AI:
    """Local implementation; the OCI gateway exposes this same interface."""
    def __init__(self, store, transport=None, providers=None):
        self.store = store
        self.cipher = local_cipher(store.root)
        self.transport = transport  # Test-only HTTP transport, never a user URL.
        self.providers = dict(installed_providers() if providers is None else providers)

    def _read(self, connection):
        row = connection.execute("SELECT value FROM metadata WHERE key='ai_config'").fetchone()
        if not row:
            return dict(DEFAULTS)
        try:
            return dict(DEFAULTS) | json.loads(self.cipher.decrypt(row[0].encode()))
        except Exception:
            raise Fault('ai_configuration_unavailable', 'A configuração de IA precisa ser recuperada pelo administrador.', 503) from None

    def settings(self):
        with self.store.transaction() as conn:
            data = self._read(conn)
        return {k: v for k, v in data.items() if k != 'api_key'} | {
            'has_key': bool(data['api_key']), 'configured': bool(data['model'] and data['api_key']),
            'distribution': 'embedded', 'protocol': '1.0'}

    def configure(self, data):
        allowed = set(DEFAULTS) | {'remove_key'}
        if set(data) - allowed or type(data.get('revision')) is not int:
            raise Fault('invalid_configuration', 'Configuração de IA inválida.', 422)
        with self.store.transaction() as conn:
            previous = self._read(conn)
            if data['revision'] != previous['revision']:
                raise Fault('revision_conflict', 'A configuração mudou. Recarregue antes de salvar.')
            updated = previous | {k: v for k, v in data.items() if k not in {'api_key', 'remove_key', 'revision'}}
            key = data.get('api_key', '')
            self._validate_key(key)
            if data.get('remove_key') is True:
                updated['api_key'] = ''
            elif key:
                updated['api_key'] = key
            self._provider(updated['provider'])
            if updated['provider'] != previous['provider'] and not key:
                updated['api_key'] = ''
            for field in ('enabled', 'allow_data', 'voice_enabled'):
                if type(updated[field]) is not bool:
                    raise Fault('invalid_configuration', 'Confira as opções de IA.', 422)
            for field in ('model', 'transcription_model'):
                if not isinstance(updated[field], str) or (updated[field] and not MODEL.fullmatch(updated[field])):
                    raise Fault('invalid_model', 'Informe um identificador de modelo válido.', 422)
            if type(updated['max_output_tokens']) is not int or not 512 <= updated['max_output_tokens'] <= 16384:
                raise Fault('invalid_configuration', 'O limite de resposta deve estar entre 512 e 16.384 tokens.', 422)
            if updated['enabled'] and not (updated['api_key'] and updated['model']):
                raise Fault('configuration_required', 'Informe a chave e o modelo para ativar a IA.', 422)
            if updated['voice_enabled'] and not updated['transcription_model']:
                raise Fault('configuration_required', 'Informe o modelo de transcrição.', 422)
            updated['revision'] = previous['revision'] + 1
            sealed = self.cipher.encrypt(canonical(updated).encode()).decode()
            conn.execute("INSERT INTO metadata(key,value) VALUES('ai_config',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (sealed,))
        return self.settings()

    def _configuration(self, revision=None):
        with self.store.transaction() as conn:
            config = self._read(conn)
        if not config['enabled'] or not config['api_key'] or not config['model']:
            raise Fault('ai_not_configured', 'Configure o modelo e a credencial nos parâmetros do assistente para conversar com a IA.', 503)
        if revision is not None and revision != config['revision']:
            raise Fault('ai_configuration_changed', 'A configuração de IA mudou durante a conversa. Envie novamente o pedido.', 409)
        return config

    @staticmethod
    def _validate_key(key):
        if not isinstance(key, str) or (key and (not 10 <= len(key) <= 512 or not key.isascii() or any(c.isspace() for c in key))):
            raise Fault('invalid_key', 'Confira a chave da API.', 422)

    def _provider(self, ident):
        if not isinstance(ident, str) or ident not in self.providers:
            raise Fault('provider_unavailable', 'A integração de IA selecionada não está instalada.', 422)
        return self.providers[ident](transport=self.transport)

    def models(self, data):
        if set(data) - {'revision', 'api_key'} or type(data.get('revision')) is not int:
            raise Fault('invalid_configuration', 'Consulta de modelos inválida.', 422)
        with self.store.transaction() as conn:
            config = self._read(conn)
        if config['revision'] != data['revision']:
            raise Fault('revision_conflict', 'A configuração mudou. Recarregue antes de consultar os modelos.', 409)
        key = data.get('api_key', '')
        self._validate_key(key)
        key = key or config['api_key']
        if not key:
            raise Fault('configuration_required', 'Informe a chave da API para consultar os modelos disponíveis.', 422)
        rows = self._provider(config['provider']).models(key)
        if (not isinstance(rows, list) or len(rows) > 10000 or any(
                not isinstance(row, dict) or not isinstance(row.get('id'), str) or not MODEL.fullmatch(row['id']) for row in rows)):
            raise Fault('invalid_model_catalog', 'A lista de modelos recebida é inválida. Tente atualizar novamente.', 502)
        # Reject responses from a key/configuration changed while the catalog was in flight.
        with self.store.transaction() as conn:
            if self._read(conn)['revision'] != config['revision']:
                raise Fault('revision_conflict', 'A configuração mudou. Recarregue antes de consultar os modelos.', 409)
        return {'items': [{'id': ident} for ident in sorted({row['id'] for row in rows})],
                'revision': config['revision']}

    def _payload(self, *, instructions, messages, tools, revision, share_data=False):
        config = self._configuration(revision)
        if share_data and not config['allow_data']:
            raise Fault('external_data_disabled', 'O envio de dados dos módulos à IA está desativado nesta instalação.', 403)
        if len(canonical([instructions, messages, tools]).encode()) > 350_000:
            raise Fault('ai_context_limit', 'O contexto excedeu o limite. Reduza a seleção ou inicie uma nova conversa.', 413)
        if len(tools) > 100 or any(t.get('type') != 'function' for t in tools):
            raise Fault('invalid_tools', 'Ferramenta fora do contrato de integração.', 422)
        return config, {'instructions': instructions, 'messages': messages, 'tools': tools}

    def turn(self, *, on_event=None, **data):
        if on_event is None:
            config, request = self._payload(**data)
            result = self._provider(config['provider']).turn(config, request)
            self._configuration(config['revision'])
            return result
        result = None
        for event in self.stream(**data):
            if event['type'] == 'result':
                result = event['result']
            else:
                on_event(event)
        return result

    def stream(self, **data):
        config, request = self._payload(**data)
        for event in self._provider(config['provider']).stream(config, request):
            if event.get('type') == 'result':
                self._configuration(config['revision'])
            yield event

    def transcribe(self, raw, mime, *, confirmed, revision=None):
        config = self._configuration(revision)
        if confirmed is not True or not config['voice_enabled']:
            raise Fault('voice_disabled', 'Ative a transcrição e confirme o envio da gravação ao serviço de IA.', 403)
        # MediaRecorder containers only. Filename/MIME are server-selected from magic.
        if not 64 <= len(raw) <= 8_000_000:
            raise Fault('audio_size', 'Grave um áudio de até 8 MB.', 413)
        if raw.startswith(b'\x1aE\xdf\xa3') and mime.split(';')[0] == 'audio/webm':
            extension, media = 'webm', 'audio/webm'
        elif len(raw) > 12 and raw[4:8] == b'ftyp' and mime.split(';')[0] == 'audio/mp4':
            extension, media = 'mp4', 'audio/mp4'
        elif raw.startswith(b'OggS') and mime.split(';')[0] == 'audio/ogg':
            extension, media = 'ogg', 'audio/ogg'
        else:
            raise Fault('invalid_audio', 'Formato de gravação não suportado.', 422)
        text = self._provider(config['provider']).transcribe(config, raw, extension, media)
        self._configuration(config['revision'])
        if not isinstance(text, str) or len(text) > 8000:
            raise Fault('invalid_transcript', 'A transcrição não pôde ser usada. Grave uma mensagem menor.', 502)
        return {'text': text, 'executed': False}
