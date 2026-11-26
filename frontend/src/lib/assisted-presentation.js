import { money } from './format';

export const difference = 'Diferença de valor';
export const waiting = 'Aguardando CBS';
export const matching = 'Valores coincidentes';
export const statuses = [
  difference, waiting, matching, 'Somente no extrato', 'Sem destaque comparável',
  'Conflito de versões', 'Cancelamento recebido', 'Evento de NFS-e em revisão', 'Conferir natureza',
];
export const chartStatuses = [matching, waiting, difference, 'Cancelamento recebido', 'Conflito de versões',
  ...statuses.filter(status => ![matching, waiting, difference, 'Cancelamento recebido', 'Conflito de versões'].includes(status))];
export const directions = [
  { id: 'recebido', label: 'Recebidas' },
  { id: 'emitido', label: 'Emitidas' },
  { id: 'indefinido', label: 'Direção não identificada' },
];

export function tone(status) {
  switch (status) {
    case matching: return 'matching';
    case difference: return 'difference';
    case waiting: return 'waiting';
    case 'Conflito de versões':
    case 'Cancelamento recebido': return 'exception';
    default: return 'neutral';
  }
}

export const value = number => number == null ? '—' : money(number);
export const returnValue = (number, present) => present ? value(number) : 'Sem retorno';
export const directionLabel = direction => ({ recebido: 'Recebida', emitido: 'Emitida' })[direction] || 'Não identificada';
export const documentLabel = row => row.number || row.doc.slice(-14);
export const originLabel = row => [row.from_dfe && 'DF-e', row.from_adn && 'ADN', row.from_client && 'Integração do cliente']
  .filter(Boolean).join(' · ');
export const formatBook = book => (({ booked: 'Escriturado', pending: 'Pendente', reviewed: 'Revisado', cancelado: 'Cancelado' })
  [book.status] || book.status) + ' · ' + book.period;
const clock = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'medium' });
export const dateTime = value => value ? clock.format(new Date(value)) : 'Sem consulta concluída';

export function compareCbs(row) {
  if (![difference, matching].includes(row.status) || row.xml_cbs == null) return null;
  const returned = row.direction === 'recebido' ? row.credit : row.direction === 'emitido' ? row.debit : null;
  return returned == null ? null : { returned, delta: returned - row.xml_cbs };
}
