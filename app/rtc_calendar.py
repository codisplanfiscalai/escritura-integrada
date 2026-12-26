"""Calendário de transição conferido em 23/12/2026.

Não classifica documentos, regime ou créditos: separa apenas a simulação do
saldo exigível na pré-apuração por competência.
"""
from copy import deepcopy

TRANSITION = {
    'decision_date': '2026-12-21',
    'bulletin_date': '2026-12-23',
    'affected_periods': ['2027-01', '2027-02'],
    'collection_start': '2027-03-01',
    'subject_to_plenary_referendum': True,
    'source': 'https://www.cgibs.gov.br/comite-gestor-do-ibs-e-receita-federal-emitem-comunicado-conjunto-sobre-adiamento-da-reforma-tributaria',
    'standard_document_test_rates_percent': {'cbs': '10.40', 'ibs': '0.10'},
    'apply_applicable_reductions': True,
    'simples_non_regular_highlight_required': False,
    'automatic_classification': False,
    'pis_cofins_credit_transition_pending_regulation': True,
}

TEST_NOTE = ('Janeiro e fevereiro de 2027: IBS e CBS apenas em teste. '
             'Os cálculos informados não geram saldo exigível nem crédito transportável. '
             'PIS/Pasep, Cofins e as demais obrigações anteriores continuam conforme o regime. '
             'Alíquotas reais de teste e reduções dependem da operação; não se presume '
             'regime regular, direito a crédito ou migração de saldo de PIS/Cofins. '
             'Fonte: comunicado conjunto RFB/CGIBS de 23/12/2026.')

def rtc_test_only(competence, tax):
    return competence in TRANSITION['affected_periods'] and str(tax).lower() in {'ibs', 'cbs'}

def transition_reference():
    return deepcopy(TRANSITION)


def project_test_ledger(row):
    """Return historical evidence explicitly, never as a current fiscal balance."""
    if not rtc_test_only(row['period'], row['tax']):
        return row
    balances = ('opening_credit_cents', 'payable_cents', 'carry_credit_cents')
    return row | {'rtc_test_period': True, 'historical_recorded_balances': {k: row[k] for k in balances},
                  **{k: 0 for k in balances}}
