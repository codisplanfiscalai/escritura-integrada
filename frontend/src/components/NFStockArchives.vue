<script setup>
import {onMounted,onUnmounted,ref} from 'vue';
import {api,can,scope,state} from '../lib/workspace';
import {dateTime,taxId} from '../lib/format';
const entries=ref([]),offset=ref(0),more=ref(false),busy=ref(false),error=ref('');
let generation=0;
async function load(next=0){
  const seq=++generation,cid=state.companyId;
  busy.value=true;error.value='';
  try{
    const data=await api(scope('/integrations/nfstock/ranges/archives?offset='+next,cid));
    if(seq!==generation || cid!==state.companyId) return;
    entries.value=data.rows;more.value=data.more;offset.value=next;
  }catch(e){if(seq===generation) error.value=e.message;}
  finally{if(seq===generation)busy.value=false;}
}
onMounted(()=>load());onUnmounted(()=>{generation++;});
</script>

<template>
  <section class="panel panel-body">
    <div class="panel-heading"><h2>XMLs de períodos sincronizados</h2><button class="button small" :disabled="busy" @click="load(offset)">Atualizar períodos</button></div>
    <p v-if="error" class="message error" role="alert">{{error}}</p>
    <div v-if="entries.length" class="table-scroll"><table><thead>
      <tr><th>Estabelecimento</th><th>Intervalo</th><th>Conclusão</th><th>Originais</th><th>Download</th></tr></thead>
      <tbody><tr v-for="job in entries" :key="job.id">
        <td>{{taxId(job.target)}}</td><td>{{job.mode==='dates'?'Emissão':'NSU'}} · {{job.start}} a {{job.end}}</td>
        <td>{{dateTime(job.updated)}}</td><td>{{job.archive_count}}</td>
        <td><a v-if="job.archive_count && can('fiscal.imports','export')" class="button small"
          :href="'/api'+scope('/integrations/nfstock/ranges/'+job.id+'/originals.zip')" download>Baixar ZIP</a>
          <span v-else>{{job.archive_count?'Exportação restrita':'Sem XML'}}</span></td>
      </tr></tbody></table></div>
    <p v-else-if="!error">{{busy?'Carregando períodos…':'Nenhum período sincronizado.'}}</p>
    <div v-if="offset || more" class="actions"><button class="button small" :disabled="busy || !offset" @click="load(offset-20)">Anterior</button>
      <button class="button small" :disabled="busy || !more" @click="load(offset+20)">Próxima</button></div>
  </section>
</template>
