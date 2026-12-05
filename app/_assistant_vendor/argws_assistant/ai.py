"""Installation-owned OpenAI configuration and bounded, stateless inference.

Provider keys never reach the browser. This module cannot execute host operations.
No connection, paid request or model download takes place at import/startup.
"""
from __future__ import annotations

import json
import re
import time

import httpx

from .contracts import Fault, canonical
from .vault import local_cipher

DEFAULTS = {'revision': 0, 'enabled': False, 'provider': 'openai', 'model': '',
            'max_output_tokens': 4096, 'allow_data': False, 'voice_enabled': False,
            'transcription_model': 'gpt-transcribe', 'api_key': ''}
MODEL = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,119}$')


class AI:
    """Local implementation; the OCI gateway exposes this same interface."""
    def __init__(self, store, transport=None):
        self.store = store
        self.cipher = local_cipher(store.root)
        self.transport = transport  # Test-only HTTP transport, never a user URL.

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
            if not isinstance(key, str) or (key and (not 10 <= len(key) <= 512 or not key.isascii() or any(c.isspace() for c in key))):
                raise Fault('invalid_key', 'Confira a chave da API.', 422)
            if data.get('remove_key') is True:
                updated['api_key'] = ''
            elif key:
                updated['api_key'] = key
            if updated['provider'] != 'openai':
                raise Fault('provider_unavailable', 'Esta versão integra a API da OpenAI.', 422)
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
            raise Fault('ai_not_configured', 'Configure a API da OpenAI nas configurações do assistente para conversar com a IA.', 503)
        if revision is not None and revision != config['revision']:
            raise Fault('ai_configuration_changed', 'A configuração de IA mudou durante a conversa. Envie novamente o pedido.', 409)
        return config

    def _post(self, endpoint, key, **kwargs):
        # Fixed vendor origin, TLS verification, no redirects/proxy inheritance,
        # no automatic retries (a retry can create another paid inference).
        try:
            with httpx.Client(timeout=httpx.Timeout(55, connect=5), follow_redirects=False,
                              trust_env=False, transport=self.transport) as client:
                with client.stream('POST', 'https://api.openai.com/v1/'+endpoint,
                                   headers={'Authorization': 'Bearer '+key}, **kwargs) as response:
                    if response.status_code in {401, 403}:
                        raise Fault('provider_credentials', 'A OpenAI recusou a credencial ou o acesso ao modelo. Confira as configurações.', 502)
                    if response.status_code == 429:
                        raise Fault('provider_limit', 'A OpenAI informou limite de uso ou saldo. Confira a conta e tente depois.', 429)
                    if response.status_code != 200:
                        raise Fault('provider_unavailable', 'A OpenAI não concluiu o pedido. Confira o modelo e tente depois.', 502)
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > 2_000_000:
                            raise Fault('provider_response_size', 'A resposta da IA excedeu o limite.', 502)
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError()
            return data
        except (httpx.HTTPError, ValueError):
            raise Fault('provider_unavailable', 'Não foi possível obter a resposta da OpenAI. Tente novamente.', 502) from None

    def _payload(self, *, instructions, messages, tools, revision, share_data=False):
        config = self._configuration(revision)
        if share_data and not config['allow_data']:
            raise Fault('external_data_disabled', 'O envio de dados dos módulos à IA está desativado nesta instalação.', 403)
        if len(canonical([instructions, messages, tools]).encode()) > 350_000:
            raise Fault('ai_context_limit', 'O contexto excedeu o limite. Reduza a seleção ou inicie uma nova conversa.', 413)
        if len(tools) > 100 or any(t.get('type') != 'function' for t in tools):
            raise Fault('invalid_tools', 'Ferramenta fora do contrato de integração.', 422)
        return config, {
            'model': config['model'], 'instructions': instructions, 'input': messages,
            'tools': tools, 'parallel_tool_calls': False, 'max_output_tokens': config['max_output_tokens'],
            'store': False, 'include': ['reasoning.encrypted_content']}

    @staticmethod
    def _result(result, model):
        if result.get('status') != 'completed' or not isinstance(result.get('output'), list):
            raise Fault('provider_incomplete', 'A IA não concluiu a resposta. Nenhuma chamada incompleta será executada.', 502)
        output, calls, texts = result['output'], [], []
        for item in output:
            if item.get('type') == 'function_call':
                try:
                    args = json.loads(item['arguments'])
                    if not isinstance(args, dict) or not isinstance(item['call_id'], str) or not isinstance(item['name'], str):
                        raise ValueError()
                    calls.append({'id': item['call_id'], 'name': item['name'], 'arguments': args})
                except (KeyError, TypeError, ValueError):
                    raise Fault('invalid_model_call', 'A IA propôs dados inválidos. Revise o pedido.', 502) from None
            elif item.get('type') == 'message':
                texts.extend(block.get('text', block.get('refusal', '')) for block in item.get('content', [])
                             if block.get('type') in {'output_text', 'refusal'})
        if len(calls) > 6:
            raise Fault('ai_step_limit', 'A IA propôs passos demais para uma única mensagem.', 422)
        return {'text': '\n'.join(texts)[:32000], 'calls': calls, 'output': output,
                'model': model, 'usage': result.get('usage', {})}

    def turn(self, *, on_event=None, **data):
        if on_event is None:
            config, payload = self._payload(**data)
            return self._result(self._post('responses', config['api_key'], json=payload), config['model'])
        result = None
        for event in self.stream(**data):
            if event['type'] == 'result':
                result = event['result']
            else:
                on_event(event)
        return result

    def stream(self, **data):
        """Only display text is incremental. Tools wait for a completed response.

        No reasoning text, partial arguments or unvalidated calls leave this layer.
        The connection is never retried; interrupted inference is not replayed.
        """
        config, payload = self._payload(**data)
        payload['stream'] = True
        started, total, result = time.monotonic(), 0, None
        try:
            with httpx.Client(timeout=httpx.Timeout(55, connect=5), follow_redirects=False,
                              trust_env=False, transport=self.transport) as client:
                with client.stream('POST', 'https://api.openai.com/v1/responses',
                                   headers={'Authorization': 'Bearer '+config['api_key']}, json=payload) as response:
                    if response.status_code in {401, 403}:
                        raise Fault('provider_credentials', 'A OpenAI recusou a credencial ou o acesso ao modelo.', 502)
                    if response.status_code == 429:
                        raise Fault('provider_limit', 'A OpenAI informou limite de uso ou saldo.', 429)
                    if response.status_code != 200:
                        raise Fault('provider_unavailable', 'A OpenAI não concluiu o pedido.', 502)
                    # Some compatible test transports return the completed JSON.
                    if response.headers.get('content-type', '').startswith('application/json'):
                        raw = bytearray()
                        for chunk in response.iter_bytes():
                            raw.extend(chunk)
                            if len(raw) > 2_000_000:
                                raise Fault('provider_response_size', 'A resposta da IA excedeu o limite.', 502)
                        result = json.loads(raw)
                    else:
                        lines = []
                        for line in response.iter_lines():
                            total += len(line.encode())
                            if total > 4_000_000 or time.monotonic()-started > 180:
                                raise Fault('provider_response_size', 'A resposta da IA excedeu o limite.', 502)
                            if line:
                                if line.startswith('data:'):
                                    lines.append(line[5:].lstrip())
                                continue
                            if not lines:
                                continue
                            encoded, lines = '\n'.join(lines), []
                            if encoded == '[DONE]':
                                break
                            event = json.loads(encoded)
                            if not isinstance(event, dict):
                                raise ValueError()
                            kind = event.get('type')
                            if kind in {'response.output_text.delta', 'response.refusal.delta'}:
                                delta = event.get('delta')
                                if not isinstance(delta, str):
                                    raise ValueError()
                                yield {'type': 'text', 'delta': delta}
                            elif kind == 'response.completed':
                                result = event.get('response')
                                break
                            elif kind in {'response.failed', 'response.incomplete', 'error'}:
                                raise Fault('provider_incomplete', 'A resposta foi interrompida. Nenhuma chamada incompleta foi executada.', 502)
                            else:
                                yield {'type': 'heartbeat'}
            if not isinstance(result, dict):
                raise Fault('provider_incomplete', 'A conexão terminou antes da resposta completa. Confira a conversa antes de reenviar.', 502)
            self._configuration(config['revision'])
            yield {'type': 'result', 'result': self._result(result, config['model'])}
        except (httpx.HTTPError, ValueError, TypeError):
            raise Fault('provider_unavailable', 'A conexão com a OpenAI foi interrompida. Confira a conversa antes de reenviar.', 502) from None

    def transcribe(self, raw, mime, *, confirmed, revision=None):
        config = self._configuration(revision)
        if confirmed is not True or not config['voice_enabled']:
            raise Fault('voice_disabled', 'Ative a transcrição e confirme o envio da gravação à OpenAI.', 403)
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
        result = self._post('audio/transcriptions', config['api_key'],
                            files={'file': ('gravacao.'+extension, raw, media)},
                            data={'model': config['transcription_model'], 'language': 'pt'})
        text = result.get('text')
        if not isinstance(text, str) or len(text) > 8000:
            raise Fault('invalid_transcript', 'A transcrição não pôde ser usada. Grave uma mensagem menor.', 502)
        return {'text': text, 'executed': False}
