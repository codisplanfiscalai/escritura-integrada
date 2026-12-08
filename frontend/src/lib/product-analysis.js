import { date, money, number } from './format';
export const routine = 'fiscal.product_analysis';
export const models = {
  summary: 'Resumo executivo',
  purchases: 'Compras por fornecedor',
  sales: 'Vendas por produto',
  margin_curve: 'Curva ABCD de margem',
  abcd: 'Curva ABCD e giro',
  inventory: 'Inventário valorizado',
  movements: 'Movimentações',
  projection: 'Projeção de margem',
};
export const controls = {
  opening: 'Saldo de abertura',
  count: 'Contagem física',
  adjust: 'Ajuste pela contagem',
  coverage: 'Cobertura das movimentações',
  alias: 'Vínculo de produto e unidade',
  operation: 'Natureza do CFOP',
  policy: 'Custos, tributos e despesas históricos',
  pricing: 'Premissas da projeção por competência',
  transfer: 'Recebimento da transferência',
  evidence: 'Valores comprovados do item',
};
export function query(filters) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(filters)) {
    if (Array.isArray(v)) {
      for (const x of v) p.append(k, String(x));
    } else if (v !== '' && v != null) p.set(k, String(v));
  }
  return p;
}
export function renderValue(k, v) {
  if (v == null || v === '') return '—';
  if (k.endsWith('_cents')) return money(v);
  if (k === 'date' || k.endsWith('_date')) return date(v);
  if (k === 'period') return v.split('-').reverse().join('/');
  if (k === 'margin_pct') return Number(v).toLocaleString('pt-BR', { maximumFractionDigits: 2 }) + '%';
  if (k === 'turnover') return number(v) + '×';
  if (k === 'share' || k === 'accumulated') return number(v) + '%';
  return typeof v === 'number' ? number(v) : v;
}
