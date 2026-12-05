"""Embedded, host-owned Assistant Core. No network or model is initialized on import."""

__version__ = '0.7.1'
MANIFEST_VERSION = '2.0'

from .contracts import Context, Operation, Manifest, Fault

__all__ = ['Context', 'Operation', 'Manifest', 'Fault', '__version__', 'MANIFEST_VERSION']
