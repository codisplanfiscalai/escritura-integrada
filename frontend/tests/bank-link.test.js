import test from 'node:test';
import assert from 'node:assert/strict';
import {bankCanLinkIndividually, suggestedBankAllocation, remainingSettlementCash, canSelectExistingSettlement} from '../src/lib/bank-link.js';

test('partial or completed movements do not open a second individual link', () => {
  assert.equal(bankCanLinkIndividually({reconciled:false,allocations:[]}),true);
  assert.equal(bankCanLinkIndividually({reconciled:false,allocations:[{id:1}]}),false);
  assert.equal(bankCanLinkIndividually({reconciled:true}),false);
});

test('allocation suggestion seeds no more than either outstanding amount', () => {
  const bank={remaining_cents:6000};
  assert.deepEqual(suggestedBankAllocation(bank,{link_mode:'allocation',title_id:9,amount_cents:10000}),{title_id:9,amount_cents:6000});
  assert.deepEqual(suggestedBankAllocation(bank,{link_mode:'allocation',title_id:9,amount_cents:4000}),{title_id:9,amount_cents:4000});
  assert.equal(suggestedBankAllocation(bank,{link_mode:'individual',title_id:9,amount_cents:6000}),null);
  assert.equal(suggestedBankAllocation({reconciled:true},{link_mode:'allocation'}),null);
});

test('existing settlement uses available cash, not nominal principal, and preserves its identity',()=>{
 const title={id:9,cancelled:0,settlements:[{id:7,amount_cents:1500,cash_cents:1600}],allocations:[{settlement_id:7,amount_cents:1000}]};
 assert.equal(remainingSettlementCash(title,title.settlements[0]),600);
 assert.equal(canSelectExistingSettlement(title),true);
 assert.deepEqual(suggestedBankAllocation({remaining_cents:800},{link_mode:'settlement',title_id:9,settlement_id:7,amount_cents:600}),{title_id:9,settlement_id:7,amount_cents:600});
 assert.equal(canSelectExistingSettlement({...title,allocations:[{settlement_id:null,amount_cents:1000}]}),false);
 assert.equal(remainingSettlementCash(title,{...title.settlements[0],reversed_at:'2026-11-08'}),0);
});
