import { date, money, number } from './format';
export const routine = 'fiscal.product_analysis';
export const titles = {
  dashboard: 'Painel',
  purchases: 'Compras e vendas',
  abcd: 'Curva ABCD e giro',
  inventory: 'Inventário',
  projection: 'Projeções',
  reports: 'Relatórios',
};
export const models = {
  summary: 'Resumo executivo',
  purchases: 'Compras por fornecedor',
  sales: 'Vendas por produto',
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
  policy: 'Premissas por competência',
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
  if (k === 'turnover') return number(v) + '×';
  if (k === 'share' || k === 'accumulated') return number(v) + '%';
  return typeof v === 'number' ? number(v) : v;
}
export const sections = Object.entries(titles).map(([id, label]) => ({ id, label }));
