import io
import unittest
from scripts.conferir_livros_fiscais import compare

class ConferenciaTest(unittest.TestCase):
    def test_mesmo_total_nao_esconde_chave_trocada_ou_linha_desdobrada(self):
        def row(v):return ('entrada','2026-09-01','1102',v,())
        details=io.StringIO()
        report=compare({'a':[row(100)],'b':[row(0)]},{'a':[row(60),row(40)],'c':[row(0)]},detail=details)
        reasons=report['chaves_por_ocorrencia']
        self.assertEqual(('divergente',1,1,1,0),(report['resultado'],reasons['ausente'],reasons['excedente'],reasons['desdobramento'],reasons['valor_por_cfop']))
        self.assertEqual(3,len(details.getvalue().splitlines()))

    def test_tributo_ausente_zero_e_valor_diferente(self):
        def book(icms):return {'a':[('saida','2026-09-01','5102',100,(0,icms,0))]}
        self.assertEqual('inconclusivo',compare(book(0),book(None),True)['resultado'])
        self.assertEqual('divergente',compare(book(0),book(12),True)['resultado'])
        self.assertEqual('equivalente_no_recorte',compare(book(0),book(0),True)['resultado'])
        self.assertEqual('inconclusivo',compare({}, {})['resultado'])
