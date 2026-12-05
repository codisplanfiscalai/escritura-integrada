"""Provider boundary: catalog, complete response, display events and transcription.

Adapters receive validated configuration and normalized instructions/messages/tools.
Tool replies use role=tool, call_id and content. Opaque continuation items returned
by an adapter are passed back only to that adapter during the same revision.
No provider fallback or network discovery occurs automatically.
"""
from typing import Protocol

DEFAULT_PROVIDER = 'openai'


class Provider(Protocol):
    def models(self, key: str) -> list[dict]: ...
    def turn(self, config: dict, data: dict) -> dict: ...
    def stream(self, config: dict, data: dict): ...
    def transcribe(self, config: dict, raw: bytes, extension: str, media: str) -> str: ...


def installed_providers():
    from .openai import OpenAIProvider
    return {'openai': OpenAIProvider}
