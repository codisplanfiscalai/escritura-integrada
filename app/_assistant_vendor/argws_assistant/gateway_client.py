"""Host-side signed transport to its own fixed-name Compose service."""
from __future__ import annotations
import base64
import json
from pathlib import Path
import time
from uuid import uuid4

import httpx

from .ai import AI
from . import __version__
from .contracts import Fault, canonical
from .gateway import KEY_PATH, signature


class Gateway:
    def __init__(self, store, key_path=KEY_PATH, transport=None):
        self.store, self.key_path, self.transport = store, Path(key_path), transport

    def request(self, path, method='GET', data=None, *, binary=False):
        body = canonical(data).encode() if data is not None else b''
        stamp, nonce = str(int(time.time())), uuid4().hex
        try:
            secret = self.key_path.read_bytes()
            if len(secret) != 32:
                raise OSError()
            headers = {'X-Core-Time': stamp, 'X-Core-Nonce': nonce,
                       'X-Core-Application': self.store.application, 'X-Core-Installation': self.store.installation,
                       'X-Core-Signature': signature(secret, method, path, stamp, nonce,
                                                    self.store.application, self.store.installation, body)}
            if data is not None:
                headers['Content-Type'] = 'application/json'
            with httpx.Client(timeout=httpx.Timeout(65 if method == 'POST' else 5, connect=2),
                              trust_env=False, follow_redirects=False, transport=self.transport) as client:
                with client.stream(method, 'http://assistant-core:8000'+path, headers=headers, content=body) as response:
                    content = bytearray()
                    for chunk in response.iter_bytes():
                        content.extend(chunk)
                        if len(content) > 2_000_000:
                            raise ValueError()
                    if response.status_code != 200:
                        # Core's error contract contains sanitized messages only.
                        problem = json.loads(content)
                        safe = {'ai_not_configured', 'ai_configuration_changed', 'external_data_disabled',
                                'provider_credentials', 'provider_limit', 'provider_unavailable', 'provider_incomplete',
                                'provider_response_size', 'invalid_model_call', 'ai_step_limit', 'ai_context_limit',
                                'revision_conflict', 'configuration_required', 'invalid_configuration', 'invalid_key',
                                'invalid_model', 'provider_unavailable', 'voice_disabled', 'audio_size', 'invalid_audio',
                                'invalid_transcript', 'invalid_model_catalog', 'installation_mismatch', 'rate_limit'}
                        if (isinstance(problem, dict) and problem.get('code') in safe and
                                isinstance(problem.get('detail'), str) and len(problem['detail']) <= 500):
                            raise Fault(problem['code'], problem['detail'], response.status_code)
                        raise Fault('core_unavailable', 'O Core de IA não concluiu o pedido. Confira a saúde e a configuração do serviço.', 503)
            return bytes(content) if binary else json.loads(content)
        except (OSError, httpx.HTTPError, ValueError):
            raise Fault('core_unavailable', 'O Core de IA está indisponível. Os módulos da aplicação continuam disponíveis.', 503) from None

    def settings(self):
        result = self.request('/internal/ai/settings')
        if result.get('protocol') != '1.0':
            raise Fault('core_incompatible', 'Atualize a integração para a versão deste Core.', 503)
        if result.get('core_version') != __version__:
            raise Fault('core_incompatible',
                        'O serviço do agente e a aplicação estão em versões diferentes. '
                        'Atualize os dois com o pacote da mesma release.', 503)
        return result

    def configure(self, data):
        return self.request('/internal/ai/settings', 'PUT', data)

    def models(self, data):
        return self.request('/internal/ai/models', 'POST', data)

    def turn(self, *, on_event=None, **data):
        if on_event is None:
            return self.request('/internal/ai/turn', 'POST', data)
        path, body = '/internal/ai/stream', canonical(data).encode()
        stamp, nonce = str(int(time.time())), uuid4().hex
        try:
            secret = self.key_path.read_bytes()
            if len(secret) != 32:
                raise OSError()
            headers = {'Content-Type': 'application/json', 'X-Core-Time': stamp, 'X-Core-Nonce': nonce,
                'X-Core-Application': self.store.application, 'X-Core-Installation': self.store.installation,
                'X-Core-Signature': signature(secret, 'POST', path, stamp, nonce,
                                            self.store.application, self.store.installation, body)}
            with httpx.Client(timeout=httpx.Timeout(65, connect=2), trust_env=False,
                              follow_redirects=False, transport=self.transport) as client:
                with client.stream('POST', 'http://assistant-core:8000'+path, headers=headers, content=body) as response:
                    if response.status_code != 200:
                        raise Fault('core_unavailable', 'O Core não iniciou a resposta. Confira a versão e a saúde do serviço.', 503)
                    total = 0
                    for line in response.iter_lines():
                        total += len(line.encode())
                        if total > 4_000_000:
                            raise ValueError()
                        if not line:
                            continue
                        event = json.loads(line)
                        if event.get('type') == 'error':
                            raise Fault('provider_unavailable', 'A resposta do Core foi interrompida. Confira os resultados antes de reenviar.', 502)
                        if event.get('type') == 'result' and isinstance(event.get('result'), dict):
                            return event['result']
                        if event.get('type') == 'heartbeat' or (event.get('type') == 'text' and isinstance(event.get('delta'), str)):
                            on_event(event)
                        else:
                            raise ValueError()
            raise Fault('provider_incomplete', 'A conexão terminou antes da resposta completa.', 502)
        except (OSError, httpx.HTTPError, ValueError, TypeError):
            raise Fault('core_unavailable', 'A conexão com o Core foi interrompida. Os módulos da aplicação continuam disponíveis.', 503) from None

    def transcribe(self, raw, mime, *, confirmed, revision=None):
        return self.request('/internal/ai/transcribe', 'POST', {
            'audio': base64.b64encode(raw).decode(), 'mime': mime, 'confirmed': confirmed, 'revision': revision})


def configured_ai(store):
    # The installer mounts this private volume. A missing/unhealthy key must not
    # silently fall back to another provider or another installation's config.
    return Gateway(store) if KEY_PATH.parent.is_dir() else AI(store)
