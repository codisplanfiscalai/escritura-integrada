export function bankCanLinkIndividually(bank) {
  return !!bank && !bank.reconciled && !bank.allocations?.length;
}

// Seed the editable draft only: the user still confirms each link and any settlement.
export function suggestedBankAllocation(bank, candidate) {
  if (!bank || bank.reconciled || !['allocation','settlement'].includes(candidate?.link_mode)) return null;
  const amount_cents = Math.min(bank.remaining_cents, candidate.amount_cents);
  return amount_cents > 0 ? {title_id: candidate.title_id, amount_cents, ...(candidate.link_mode==='settlement'?{settlement_id:candidate.settlement_id}:{})} : null;
}

// Cash available on an existing settlement is independent of principal.
export function remainingSettlementCash(title,settlement) {
  if(!settlement||settlement.reversed_at)return 0;
  return Math.max(0,settlement.cash_cents-(title.allocations||[]).filter(a=>a.settlement_id===settlement.id).reduce((sum,a)=>sum+a.amount_cents,0));
}
export function canSelectExistingSettlement(title) {
  return !title.cancelled&&!(title.allocations||[]).some(a=>a.settlement_id==null)&&
    (title.settlements||[]).some(s=>remainingSettlementCash(title,s)>0);
}
