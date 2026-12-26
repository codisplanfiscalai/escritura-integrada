"""Current provider adapter. Vendor protocol stays behind the inference contract."""
from __future__ import annotations
import json
import time
import httpx
from ..contracts import Fault


class OpenAIProvider:
    def __init__(self, transport=None):
        self.transport = transport

    def _request(self, method, endpoint, key, **kwargs):
        # Fixed vendor origin, TLS verification, no redirects/proxy inheritance,
        # no automatic retries (a retry can create another paid inference).
        try:
            with httpx.Client(timeout=httpx.Timeout(55, connect=5), follow_redirects=False,
                              trust_env=False, transport=self.transport) as client:
                with client.stream(method, 'https://api.openai.com/v1/'+endpoint,
                                   headers={'Authorization': 'Bearer '+key}, **kwargs) as response:
                    if response.status_code in {401, 403}:
                        raise Fault('provider_credentials', 'O serviço de IA recusou a credencial ou o acesso ao modelo. Confira as configurações.', 502)
                    if response.status_code == 429:
                        raise Fault('provider_limit', 'O serviço de IA informou limite de uso ou saldo. Confira a conta e tente depois.', 429)
                    if response.status_code == 400:
                        raise Fault('invalid_model', 'O modelo selecionado não aceitou esta operação. Confira sua compatibilidade nos parâmetros.', 422)
                    if response.status_code != 200:
                        raise Fault('provider_unavailable', 'O serviço de IA não concluiu o pedido. Confira o modelo e tente depois.', 502)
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
            raise Fault('provider_unavailable', 'Não foi possível obter a resposta do serviço de IA. Tente novamente.', 502) from None

    def models(self, key):
        result = self._request('GET', 'models', key)
        if not isinstance(result.get('data'), list) or result.get('has_more'):
            raise Fault('invalid_model_catalog', 'A lista de modelos recebida está incompleta ou inválida. Tente atualizar novamente.', 502)
        return result['data']

    @staticmethod
    def _payload(config, data):
        messages = [({'type': 'function_call_output', 'call_id': item['call_id'], 'output': item['content']}
                     if item.get('role') == 'tool' else item) for item in data['messages']]
        return {'model': config['model'], 'instructions': data['instructions'], 'input': messages,
                'tools': data['tools'], 'parallel_tool_calls': False, 'max_output_tokens': config['max_output_tokens'],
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

    def turn(self, config, data):
        return self._result(self._request('POST', 'responses', config['api_key'],
                                         json=self._payload(config, data)), config['model'])

    def stream(self, config, data):
        """Only display text is incremental. Tools wait for a completed response.

        No reasoning text, partial arguments or unvalidated calls leave this layer.
        The connection is never retried; interrupted inference is not replayed.
        """
        payload = self._payload(config, data)
        payload['stream'] = True
        started, total, result = time.monotonic(), 0, None
        try:
            with httpx.Client(timeout=httpx.Timeout(55, connect=5), follow_redirects=False,
                              trust_env=False, transport=self.transport) as client:
                with client.stream('POST', 'https://api.openai.com/v1/responses',
                                   headers={'Authorization': 'Bearer '+config['api_key']}, json=payload) as response:
                    if response.status_code in {401, 403}:
                        raise Fault('provider_credentials', 'O serviço de IA recusou a credencial ou o acesso ao modelo.', 502)
                    if response.status_code == 429:
                        raise Fault('provider_limit', 'O serviço de IA informou limite de uso ou saldo.', 429)
                    if response.status_code == 400:
                        raise Fault('invalid_model', 'O modelo selecionado não aceitou esta operação. Confira sua compatibilidade nos parâmetros.', 422)
                    if response.status_code != 200:
                        raise Fault('provider_unavailable', 'O serviço de IA não concluiu o pedido.', 502)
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
            yield {'type': 'result', 'result': self._result(result, config['model'])}
        except (httpx.HTTPError, ValueError, TypeError):
            raise Fault('provider_unavailable', 'A conexão com o serviço de IA foi interrompida. Confira a conversa antes de reenviar.', 502) from None

    def transcribe(self, config, raw, extension, media):
        result = self._request('POST', 'audio/transcriptions', config['api_key'],
                              files={'file': ('gravacao.'+extension, raw, media)},
                              data={'model': config['transcription_model'], 'language': 'pt'})
        return result.get('text')
