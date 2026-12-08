import assert from 'node:assert/strict';
import test from 'node:test';
import {batchSelection, selectedEstablishments} from '../src/nfceBatchSelection.js';

const first='TEST0001000111', second='TEST0002000122';
const key=(est,n)=>'292601'+est+'65'+String(n).padStart(22,'0');

test('agrupa a seleção por estabelecimento e preserva as chaves das outras páginas',()=>{
  const current=Array.from({length:16},(_,i)=>key(i%2?second:first,i)).reverse();
  assert.deepEqual(selectedEstablishments(current),[second,first]);
  for(const est of [first,second]) {
    const group=batchSelection('keys',[...current,current[0]],est,'termo');
    assert.deepEqual(group.keys,current.filter(k=>k.slice(6,20)===est).sort());
    assert.equal(group.keys.length,8);
  }
});

test('todos os pendentes transmite o filtro sem limitar o lote às chaves da página',()=>{
  assert.deepEqual(batchSelection('all_pending',[key(first,1)],first,'1234'),{mode:'all_pending',q:'1234'});
  assert.deepEqual(batchSelection('all_pending',[],second,''),{mode:'all_pending',q:''});
});
