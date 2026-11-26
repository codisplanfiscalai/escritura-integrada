export const certificateStates = {
  missing:'Sem A1', unavailable:'Validade indisponível', future:'Aguardando validade',
  expired:'Vencido', expiring:'A vencer', valid:'Válido',
};
export const needsCertificateAttention = row => ['expiring','expired','unavailable','future'].includes(row.status);
