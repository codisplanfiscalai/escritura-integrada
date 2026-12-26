<script setup>
import {ref,onMounted,onUnmounted,computed,watch} from 'vue';
import BaseModal from './BaseModal.vue';
import {state,api,scope,changed,notify,ask,can} from '../lib/workspace';
import {amount,inputMoney,cents,money,uid,date} from '../lib/format';
import {remainingSettlementCash,canSelectExistingSettlement} from '../lib/bank-link';
const props=defineProps({bank:Object});const emit=defineEmits(['close']);
const cid=state.companyId,period=state.period,module=state.module;
const titles=ref([]),error=ref(''),busy=ref(false),loading=ref(true),reason=ref(''),settle=ref(false),key=uid();
const existing=ref(!!props.bank.suggested?.settlement_id);
const rows=ref([{title_id:props.bank.suggested?.title_id??'',settlement_id:props.bank.suggested?.settlement_id??'',amount:inputMoney(props.bank.suggested?.amount_cents??props.bank.remaining_cents)}]);
const compatible=computed(()=>titles.value.filter(t=>!t.cancelled&&t.kind===(props.bank.amount_cents>0?'receivable':'payable')&&(!existing.value||canSelectExistingSettlement(t))));
const sum=computed(()=>rows.value.reduce((s,r)=>s+(cents(r.amount)||0),0));
function titleFor(r){return compatible.value.find(t=>t.id===r.title_id);}
function options(r){const t=titleFor(r);return t?(t.settlements||[]).filter(s=>remainingSettlementCash(t,s)>0):[];}
function choose(r){const t=titleFor(r),s=options(r).find(s=>s.id===r.settlement_id);if(t&&s){const rest=props.bank.remaining_cents-rows.value.filter(other=>other!==r).reduce((n,other)=>n+(cents(other.amount)||0),0);r.amount=inputMoney(Math.min(remainingSettlementCash(t,s),Math.max(0,rest)));}}
function add(){rows.value.push({title_id:'',settlement_id:'',amount:''});}
watch(existing,()=>{settle.value=false;rows.value=[{title_id:'',settlement_id:'',amount:inputMoney(props.bank.remaining_cents)}];});
const invalid=computed(()=>loading.value||!can('financial.reconciliation','edit')||(existing.value&&!can('financial.settlements','read'))||(!existing.value&&settle.value&&!can('financial.settlements','settle'))||sum.value>props.bank.remaining_cents||
 rows.value.some(r=>!titleFor(r)||!(cents(r.amount)>0)||(existing.value&&(!options(r).some(s=>s.id===r.settlement_id&&cents(r.amount)<=remainingSettlementCash(titleFor(r),s)))))||
 new Set(rows.value.map(r=>existing.value?`${r.title_id}:${r.settlement_id}`:r.title_id)).size!==rows.value.length);
let alive=true;
onMounted(async()=>{state.editor={name:'Rateio bancário',companyId:cid};try{const data=await api(scope('/titles',cid));if(alive&&cid===state.companyId)titles.value=data;}catch(e){if(alive)error.value=e.message;}finally{if(alive)loading.value=false;}});
onUnmounted(()=>{alive=false;state.editor=null;});
async function close(){if(busy.value)return;if(reason.value&&!await ask({title:'Descartar rateio?',message:'O rateio ainda não foi confirmado.',confirmLabel:'Descartar'}))return;emit('close');}
async function save(){
 if(busy.value||invalid.value||state.contextBusy||cid!==state.companyId||period!==state.period||module!==state.module)return;
 busy.value=true;error.value='';
 try{await api(scope(`/banks/${props.bank.id}/allocate`,cid),{method:'POST',body:{reason:reason.value,settle:!existing.value&&settle.value,idempotency_key:key,allocations:rows.value.map(r=>({title_id:r.title_id,amount:amount(r.amount),version:titleFor(r)?.version,...(existing.value?{settlement_id:r.settlement_id}:{})}))}});
 changed();notify(existing.value?'Baixas existentes vinculadas, sem alterar os saldos.':settle.value?'Conciliação e baixas financeiras registradas.':'Conciliação registrada sem gerar baixa.');emit('close');
 }catch(e){error.value=e.message;}finally{busy.value=false;}
}
</script>
<template><BaseModal title="Conciliar por rateio" :subtitle="bank.description" wide @close="close">
<p v-if="error" class="message error">{{error}}</p>
<p>Disponível no banco: {{money(bank.remaining_cents)}} · alocado nesta operação: {{money(sum)}}</p>
<form id="allocation-form" @submit.prevent="save">
<label v-if="can('financial.settlements','read')" class="choice-card"><input v-model="existing" type="checkbox" :disabled="busy"/><div><strong>Vincular baixas já registradas</strong><small>Confere o caixa efetivo, inclusive juros, multas e descontos, sem gerar novas baixas.</small></div></label>
<div v-for="(r,i) in rows" :key="i" class="form-grid three">
<label>Título<select v-model.number="r.title_id" required @change="r.settlement_id=''"><option value="">Selecione</option><option v-for="t in compatible" :key="t.id" :value="t.id">#{{t.id}} · {{t.partner_name}} · {{t.description}} · {{money(t.amount_cents)}}</option></select></label>
<label v-if="existing">Baixa existente<select v-model.number="r.settlement_id" required @change="choose(r)"><option value="">Selecione</option><option v-for="s in options(r)" :key="s.id" :value="s.id">#{{s.id}} · {{date(s.date)}} · caixa {{money(s.cash_cents)}} · disponível {{money(remainingSettlementCash(titleFor(r),s))}}</option></select></label>
<label>Valor do vínculo (R$)<input v-model="r.amount" required inputmode="decimal"/></label>
<button type="button" class="text-button" @click="rows.splice(i,1)" :disabled="rows.length===1">Remover</button></div>
<button type="button" class="button outline" @click="add">Adicionar {{existing?'baixa':'título'}} ao rateio</button>
<label>Justificativa *<textarea v-model="reason" required/></label>
<label v-if="!existing" class="choice-card"><input v-model="settle" type="checkbox" :disabled="!can('financial.settlements','settle')"/><div><strong>Também registrar baixas pelo valor de cada vínculo</strong><small>Usa a data do extrato e abate o principal. Não gera juros, descontos ou lançamento contábil.</small></div></label>
<p class="message subtle">{{existing?'Será vinculado somente o caixa das baixas selecionadas; não haverá nova baixa ou contabilização.':settle?'Esta ação concilia e baixa os títulos na data do extrato.':'Esta ação apenas concilia. Os saldos financeiros não serão alterados.'}}</p>
</form><template #footer><button class="button" @click="close" :disabled="busy">Cancelar</button><button class="button primary" form="allocation-form" :disabled="busy||invalid">{{!existing&&settle?'Conciliar e baixar':'Confirmar vínculos'}}</button></template></BaseModal></template>
