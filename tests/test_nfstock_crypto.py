"""Regressão macOS x64 e compatibilidade com tokens salvos antes da correção."""
import base64
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.core import DomainError
from app.nfstock import NFStock


class NFStockCryptoTests(unittest.TestCase):
    def test_original_envelope_and_new_writes_are_byte_compatible(self):
        # Vetor produzido uma vez com a AESGCM da versão anterior.
        legacy = 'AAECAwQFBgcICQoLIWuub7CXpzb5Lvzu30y4K0XOBA0uhUGarv3VkC0='
        config = {'connection':'fixture','crm':'000052','protected':legacy}
        integration = NFStock(None,vault=SimpleNamespace(key=lambda *_args,**_kw:bytes(range(32))))
        self.assertEqual('fixture-token',integration.token(42,config))
        with patch('app.nfstock.secrets.token_bytes',return_value=bytes(range(12))):
            self.assertEqual(legacy,integration.token(42,config,'fixture-token'))
        with self.assertRaises(DomainError):
            integration.token(43,config)
        corrupted=bytearray(base64.b64decode(legacy))
        corrupted[-1]^=1
        with self.assertRaises(DomainError):
            integration.token(42,config|{'protected':base64.b64encode(corrupted).decode()})
