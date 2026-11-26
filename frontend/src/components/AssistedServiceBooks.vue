<script setup>
import { computed, ref, watch } from 'vue';
import { api, can, navigate, scope, state } from '../lib/workspace';
import { money, taxId } from '../lib/format';
const props = defineProps({period:String,env:String});
const empty={rows:[],totals:{}};
const data=ref(empty), error=ref(''), loading=ref(false), book=ref('outgoing');
const labels={outgoing:'Serviços prestados',incoming:'Serviços tomados'};
const fields=[['accounting','Valor contábil'],['base','Base de ISS'],['iss','ISS'],['iss_withheld','ISS retido']];
const shown=computed(()=>data.value.rows.filter(row=>row.direction===book.value));
const totals=computed(()=>data.value.totals[book.value]||{});
const amount=value=>value==null?'—':money(value);
watch(()=>[state.companyId,props.period,props.env],async([companyId,period,env],_,cleanup)=>{
  data.value=empty;error.value='';loading.value=false;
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
  <section class="panel service-basis">
    <div class="panel-heading"><h2>Base escriturada de serviços</h2>
      <button v-if="can('fiscal.assessments','read')" class="button" @click="navigate('assessments')">Abrir apurações e ajustes</button></div>
    <div class="actions"><button v-for="(label,direction) in labels" :key="direction" class="button"
      :class="{primary:book===direction}" :aria-pressed="book===direction" @click="book=direction">{{ label }}</button></div>
    <p v-if="env!=='beta-producao'">A base de serviços escriturados usa o ambiente de produção.</p>
    <p v-else>Valores registrados no livro de serviços. Notas com evento ou versão em conferência ficam fora dos subtotais.</p>
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <div v-if="env==='beta-producao'" class="table-scroll">
      <table>
        <thead><tr><th>Nota</th><th>Estabelecimento</th><th>Participante</th>
          <th v-for="([key,label]) in fields" :key="key">{{ label }}</th><th>Conferência</th></tr></thead>
        <tbody><tr v-for="row in shown" :key="row.document_id">
          <td><button v-if="can('fiscal.documents','read')" class="text-button" @click="registered(row)">{{ row.number }}</button><span v-else>{{ row.number }}</span></td>
          <td>{{ taxId(row.target) }}</td><td>{{ row.partner }}</td>
          <td v-for="([key]) in fields" :key="key">{{ amount(row.values[key]) }}</td>
          <td>{{ row.in_totals ? 'Escriturado' : row.problem || 'Revisão fiscal pendente' }}</td>
        </tr><tr v-if="!shown.length"><td colspan="8">{{ loading ? 'Consultando serviços…' : 'Nenhuma NFS-e escriturada para este filtro.' }}</td></tr></tbody>
        <tfoot v-if="shown.length"><tr><th colspan="3">Subtotal · {{ totals.documents || 0 }} nota(s)</th>
          <th v-for="([key]) in fields" :key="key">{{ amount(totals[key]) }}</th><th></th></tr></tfoot>
      </table>
    </div>
  </section>
</template>

<style scoped>
.service-basis{padding:14px}.service-basis>.actions{margin-block:12px}.service-basis>p{margin-block:8px;color:var(--muted)}
</style>
