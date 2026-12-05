<script setup>
import {onMounted,onUnmounted,ref} from 'vue';
import {api,can,scope,state} from '../lib/workspace';
import {dateTime,taxId} from '../lib/format';

const rows=ref([]),offset=ref(0),more=ref(false),busy=ref(false),error=ref('');
const search=ref(''),filter=ref('');
const states={fila:'Aguardando conferência',concluido:'Conferido',parcial:'Conferência parcial',revisao:'Em revisão'};
let generation=0;
async function load(next=0){
  const seq=++generation,cid=state.companyId;
  busy.value=true;error.value='';
  try{
    const query=new URLSearchParams({offset:next,q:filter.value});
    const data=await api(scope('/integrations/nfstock/originals?'+query,cid));
    if(seq!==generation || cid!==state.companyId) return;
    rows.value=data.rows;more.value=data.more;offset.value=next;
  }catch(e){if(seq===generation)error.value=e.message;}
  finally{if(seq===generation)busy.value=false;}
}
function find(){filter.value=search.value.trim();load();}
onMounted(()=>load());
onUnmounted(()=>{generation++;});
</script>

<template>
  <section class="panel panel-body">
    <div class="panel-heading"><h2>XMLs recebidos da empresa</h2><button class="button small" :disabled="busy" @click="load(offset)">Atualizar</button></div>
    <form class="actions" @submit.prevent="find"><label>Chave, CNPJ, competência ou arquivo<input v-model="search" maxlength="64" type="search"></label>
      <button class="button" :disabled="busy">Pesquisar</button></form>
    <p v-if="error" class="message error" role="alert">{{error}}</p>
    <div v-if="rows.length" class="table-scroll"><table><thead><tr><th>Documento</th><th>Estabelecimento</th><th>Competência</th><th>Recebido em</th><th>Situação</th><th v-if="can('fiscal.imports','export')">Arquivo</th></tr></thead>
      <tbody><tr v-for="row in rows" :key="row.protocol">
        <td>{{row.layout || 'XML'}}<small class="cell-secondary">{{row.doc || row.filename}}</small></td>
        <td>{{taxId(row.establishment)}}</td><td>{{row.competence || '—'}}</td><td>{{dateTime(row.created)}}</td><td>{{states[row.state] || row.state}}</td>
        <td v-if="can('fiscal.imports','export')"><a class="button small" download :href="'/api'+scope('/integrations/nfstock/originals/'+row.protocol+'.xml')">Baixar XML</a></td>
      </tr></tbody></table></div>
    <p v-else-if="!error">{{busy?'Carregando acervo…':filter?'Nenhum XML corresponde à pesquisa.':'Nenhum XML do NF-Stock recebido para esta empresa.'}}</p>
    <div v-if="offset || more" class="actions"><button class="button small" :disabled="busy || !offset" @click="load(offset-30)">Anterior</button>
      <button class="button small" :disabled="busy || !more" @click="load(offset+30)">Próxima</button></div>
  </section>
</template>
