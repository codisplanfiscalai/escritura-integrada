<script setup>
import { computed, ref, watch } from 'vue';
import { api, can, navigate, scope, state } from '../lib/workspace';
import { money, taxId } from '../lib/format';
const props = defineProps({period:String,env:String});
const empty={rows:[],totals:{}};
const data=ref(empty), error=ref(''), loading=ref(false), book=ref('outgoing');
const labels={outgoing:'Serviços prestados',incoming:'Serviços tomados'};
const fields=[['accounting','Valor contábil'],['base','Base de ISS'],['iss','ISS'],['iss_withheld','ISS retido']];
const search = ref(''), reviewOnly = ref(false);
const notes = computed(() => data.value.rows.filter(row => row.direction === book.value));
const shown = computed(() => {
  const text = search.value.trim().toLocaleLowerCase('pt-BR');
  return notes.value.filter(row => (!reviewOnly.value || !row.in_totals) &&
    [row.number, row.partner, row.target].some(item => String(item ?? '').toLocaleLowerCase('pt-BR').includes(text)));
});
const pending = computed(() => notes.value.filter(row => !row.in_totals).length);
const totals=computed(()=>data.value.totals[book.value]||{});
const amount=value=>value==null?'—':money(value);
watch(()=>[state.companyId,props.period,props.env],async([companyId,period,env],_,cleanup)=>{
  data.value=empty;error.value='';loading.value=false;search.value='';reviewOnly.value=false;
  if(!companyId||!period)return;
  const request=new AbortController();
  cleanup(()=>request.abort());
  loading.value=true;
  try{
    const result=await api(scope('/assisted/service-books?'+new URLSearchParams({period,env}),companyId),{signal:request.signal});
    if(!request.signal.aborted)data.value=result;
  }catch(e){if(!request.signal.aborted)error.value=e.message;}
  finally{if(!request.signal.aborted)loading.value=false;}
},{immediate:true});
function registered(row){
  state.serviceDocument={companyId:state.companyId,id:row.document_id,period:props.period,direction:row.direction,service:true};
  navigate('documents');
}
</script>

<template>
  <section class="panel rtc-register-summary">
    <div class="rtc-panel-heading">
      <div><h2>Base escriturada de serviços</h2><p class="rtc-note">Valores do livro de serviços por direção.</p></div>
      <button v-if="can('fiscal.assessments','read')" class="text-button" type="button" @click="navigate('assessments')">Apurações e ajustes →</button>
    </div>
    <div class="rtc-service-filters">
      <label>Livro de serviços
        <select v-model="book" aria-label="Livro de serviços"><option v-for="(label,direction) in labels" :key="direction" :value="direction">{{ label }}</option></select>
      </label>
      <label v-if="env==='beta-producao'">Buscar nota<input v-model="search" type="search" placeholder="Número, participante ou estabelecimento"></label>
      <label v-if="env==='beta-producao'" class="rtc-inline-check"><input v-model="reviewOnly" type="checkbox"> Somente pendências</label>
    </div>
    <p v-if="env!=='beta-producao'" class="rtc-note">A base de serviços escriturados usa o ambiente de produção.</p>
    <template v-else>
      <dl class="rtc-register-totals rtc-service-totals">
        <div><dt>Notas no subtotal</dt><dd>{{ totals.documents ?? (loading || error ? '—' : 0) }}</dd><small v-if="pending" class="rtc-warning-text">{{ pending }} em conferência</small></div>
        <div v-for="[key,label] in fields" :key="key"><dt>{{ label }}</dt><dd>{{ amount(totals[key]) }}</dd></div>
      </dl>
      <p class="rtc-note">Os indicadores mostram o livro selecionado. Notas com pendências ficam fora dos subtotais.</p>
    </template>
  </section>
  <section v-if="env==='beta-producao'" class="panel rtc-flow-list">
    <header class="rtc-block-heading rtc-panel-heading"><h2>{{ labels[book] }}</h2><span class="rtc-note">{{ shown.length }} nota(s) na lista</span></header>
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <p v-else-if="!shown.length" class="rtc-empty" role="status">{{ loading ? 'Consultando serviços…' : 'Nenhuma NFS-e escriturada para este filtro.' }}</p>
    <article v-for="row in shown" :key="row.document_id" class="rtc-flow-row">
      <div class="rtc-panel-heading">
        <div>
          <button v-if="can('fiscal.documents','read')" class="text-button rtc-note-id" type="button" @click="registered(row)">NFS-e {{ row.number }}</button>
          <h3 v-else>NFS-e {{ row.number }}</h3>
          <p>{{ row.partner }}</p><small class="rtc-note">Estabelecimento {{ taxId(row.target) }}</small>
        </div>
        <span class="badge rtc-status" :data-tone="row.in_totals ? 'matching' : 'difference'">{{ row.in_totals ? 'Escriturado' : 'Conferência pendente' }}</span>
      </div>
      <dl class="rtc-flow-values">
        <div v-for="[key,label] in fields" :key="key"><dt>{{ label }}</dt><dd>{{ amount(row.values[key]) }}</dd></div>
      </dl>
      <p v-if="!row.in_totals" class="rtc-job-detail">{{ row.problem || 'Revisão fiscal pendente' }}</p>
    </article>
  </section>
</template>
