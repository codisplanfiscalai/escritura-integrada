<script setup>
import {ref,reactive,computed,onMounted} from 'vue';
import BaseModal from './BaseModal.vue';
import AccountSelect from './AccountSelect.vue';
import {api,scope,state,can} from '../lib/workspace';
const props=defineProps({targets:Array});
const emit=defineEmits(['close','saved']);
const rules=ref([]),models=ref([]),accounts=ref([]),error=ref(''),busy=ref(false);
const form=reactive({scope:'company',target:'',direction:'',service_code:'',valid_from:state.period+'-01',valid_to:'',
  base:true,iss:false,iss_withheld:true,source:'',model_id:null,retention_accounts:{}});
const labels={iss_withheld:'ISS retido',inss:'INSS',irrf:'IRRF',csll:'CSLL',pis:'PIS',cofins:'Cofins'};
const version=computed(()=>Math.max(0,...rules.value.filter(p=>['scope','target','direction','service_code'].every(k=>p[k]===form[k])).map(p=>p.version)));
onMounted(async()=>{try{
  rules.value=await api(scope('/service-books/profiles'));
  if(can('accounting.histories','read')) models.value=await api(scope('/masters/accounting_model'));
  if(can('accounting.accounts','read')) accounts.value=await api(scope('/accounts'));
}catch(e){error.value=e.message;}});
async function save(){busy.value=true;error.value='';try{
  const retention_accounts=Object.fromEntries(Object.entries(form.retention_accounts).filter(([,v])=>v).map(([k,v])=>[k,Number(v)]));
  await api(scope('/service-books/profiles'),{method:'POST',body:{...form,model_id:form.model_id||null,retention_accounts,expected_version:version.value}});
  emit('saved');
}catch(e){error.value=e.message;}finally{busy.value=false;}}
</script>
<template><BaseModal title="Perfil de serviços" wide @close="!busy&&emit('close')">
<form @submit.prevent="save"><div class="form-grid">
<label>Abrangência<select v-model="form.scope"><option value="company">Empresa</option><option v-if="state.session?.user?.role==='admin'" value="global">Padrão global</option></select></label>
<label>Estabelecimento<select v-model="form.target"><option value="">Todos</option><option v-for="t in targets" :key="t">{{t}}</option></select></label>
<label>Operação<select v-model="form.direction"><option value="">Ambas</option><option value="outgoing">Prestados</option><option value="incoming">Tomados</option></select></label>
<label>Código nacional do serviço<input v-model="form.service_code" placeholder="Todos"/></label>
<label>Vigência inicial<input v-model="form.valid_from" type="date" required/></label><label>Vigência final<input v-model="form.valid_to" type="date"/></label></div>
<fieldset><legend>Valores escriturados</legend>Valor contábil
<label><input type="checkbox" v-model="form.base"/> Base de cálculo</label>
<label><input type="checkbox" v-model="form.iss"/> ISS</label>
<label><input type="checkbox" v-model="form.iss_withheld"/> ISS retido quando aplicável</label></fieldset>
<details v-if="form.scope==='company'&&can('accounting.accounts','edit')"><summary>Modelo contábil e contas de retenção</summary>
<label>Modelo vigente<select v-model="form.model_id"><option :value="null">Pendente de mapeamento</option><option v-for="m in models" :key="m.id" :value="m.id">{{m.code}} · {{m.name}}</option></select></label>
<div class="form-grid"><label v-for="(label,k) in labels" :key="k">{{label}}<AccountSelect v-model="form.retention_accounts[k]" :accounts="accounts"/></label></div></details>
<label>Fundamento da configuração<input v-model="form.source" required maxlength="1000"/></label>
<p v-if="error" class="message error" role="alert">{{error}}</p>
<button class="button primary" :disabled="busy">Publicar versão {{version+1}}</button></form>
<details v-if="rules.length"><summary>Histórico de perfis</summary><p v-for="p in rules" :key="p.created_at">{{p.valid_from}} · {{p.target||'Todos os estabelecimentos'}} · v{{p.version}} · {{p.source}}</p></details>
</BaseModal></template>
