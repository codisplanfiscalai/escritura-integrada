<script setup>
import {computed, onActivated, onDeactivated, onUnmounted, ref, watch} from 'vue';
import CompanySyncSettings from '../components/CompanySyncSettings.vue';
import ReceptionAutomationSettings from '../components/ReceptionAutomationSettings.vue';
import BaseModal from '../components/BaseModal.vue';
import {api, can, captureContext, company, contextMatches, navigate, saveDownload, scope, state, useResource} from '../lib/workspace';
import {dateTime, taxId} from '../lib/format';

const target=ref(''), origin=ref(''), status=ref(''), offset=ref(0), checked=ref([]);
const settings=ref(''), search=ref(''), appliedSearch=ref('');
const receipt=ref(null), input=ref(null), busy=ref(false), notice=ref(''), failure=ref('');
const statuses={fila:'Na fila', concluido:'Concluído', parcial:'Parcial', revisao:'Em revisão',
  disponivel:'Disponível', evento:'Evento', aguardando_xml:'Aguardando XML'};
const {data, loading, error, reload}=useResource(() => api(scope('/fiscal-monitor?'+
  new URLSearchParams({target:target.value, origin:origin.value, status:status.value, search:appliedSearch.value, offset:offset.value}))),null);
const uploadTarget=computed(()=>target.value || company.value?.tax_id);
let timer, generation=0;

function clearAction() {
  generation++; busy.value=false; settings.value=''; receipt.value=null; checked.value=[]; notice.value=''; failure.value='';
}
watch(()=>[state.companyId,state.period,state.session?.user?.id],()=>{
  clearAction(); search.value=''; appliedSearch.value=''; target.value=''; origin.value=''; status.value=''; offset.value=0;
});
watch([target,origin,status,appliedSearch],()=>{offset.value=0; checked.value=[]; reload();});
watch(offset,()=>{checked.value=[]; reload();});
watch(data,value=>{checked.value=checked.value.filter(key=>value?.rows.some(row=>row.protocol===key));});
onActivated(()=>{timer=setInterval(()=>{if(!document.hidden && !busy.value && !loading.value && !receipt.value) reload();},30000);});
onDeactivated(()=>{clearInterval(timer); clearAction();});
onUnmounted(()=>clearInterval(timer));

async function act(callback) {
  if(busy.value || state.contextBusy) return;
  const id=++generation, ctx=captureContext();
  const current=()=>id===generation && contextMatches(ctx) && !state.contextBusy;
  busy.value=true; failure.value=''; notice.value='';
  try { await callback(ctx,current); }
  catch(e) { if(current()) failure.value=e.message; }
  finally { if(id===generation) busy.value=false; }
}
function upload(event) {
  const files=Array.from(event.target.files), est=uploadTarget.value;
  event.target.value='';
  if(!files.length || !est) return;
  return act(async(ctx,current)=>{
    let sent=0;
    try {
      for(const file of files) {
        if(!current()) return;
        const query=new URLSearchParams({target:est,filename:file.name});
        await api(scope('/fiscal-monitor/files?'+query,ctx.companyId),{method:'POST',body:file,context:ctx});
        sent++;
      }
    } finally {
      if(current()) {notice.value=sent+' de '+files.length+' arquivo(s) recebido(s) para conferência.'; await reload();}
    }
  });
}
function inspect(row) {
  return act(async(ctx,current)=>{
    const detail=await api(scope('/assisted/inbox/'+row.protocol,ctx.companyId),{context:ctx});
    if(current()) receipt.value=detail;
  });
}
function original(position) {
  const batch=receipt.value;
  return act(async(ctx,current)=>{
    const file=batch.files.find(f=>f.position===position);
    const path='/assisted/inbox/'+batch.protocol+'/original'+(file?'?position='+position:'');
    const blob=await api(scope(path,ctx.companyId),{responseType:'blob',context:ctx});
    if(current()) saveDownload(blob,file?.filename || batch.filename);
  });
}
function retry() {
  const key=receipt.value.protocol;
  return act(async(ctx,current)=>{
    await api(scope('/fiscal-monitor/'+key+'/retry',ctx.companyId),{method:'POST',context:ctx});
    if(current()) {receipt.value=null; notice.value='Protocolo devolvido à fila.'; await reload();}
  });
}
function archive() {
  return act(async(ctx,current)=>{
    const query=new URLSearchParams(checked.value.map(key=>['protocols',key]));
    const blob=await api(scope('/fiscal-monitor/archive?'+query,ctx.companyId),{responseType:'blob',context:ctx});
    if(current()) saveDownload(blob,'monitor-fiscal-'+ctx.companyId+'.zip');
  });
}
</script>

<template>
  <div class="view">
    <header class="view-heading"><div><h1>Monitor Fiscal</h1><p>{{ company?.name }}</p></div>
      <div class="actions">
        <button class="button" :disabled="loading || busy" @click="reload">Atualizar</button>
        <button v-if="can('fiscal.imports','import')" class="button primary" :disabled="busy || !uploadTarget"
          @click="input.click()">Receber XML ou ZIP</button>
        <input ref="input" type="file" multiple accept=".xml,.zip" hidden @change="upload">
      </div>
    </header>
    <p v-if="error || (failure && !receipt)" class="message error" role="alert">{{ error || failure }}</p>
    <p v-if="notice" class="message info" role="status">{{ notice }}</p>
    <section class="panel panel-body">
      <h2>Fontes de captura</h2>
      <div class="actions">
        <button v-if="can('system.integrations')" class="button" @click="navigate('nfstock')">NF-Stock</button>
        <button class="button" @click="navigate('dfe')">DF-e e manifestação</button>
        <button class="button" @click="navigate('nfse-national')">NFS-e Nacional</button>
        <button v-if="can('system.companies')" class="button" @click="settings='schedule'">Agendar coleta com certificado</button>
        <button v-if="can('system.integrations','create')" class="button" @click="settings='sync'">Instalações do sincronizador</button>
        <button class="button" @click="navigate('downloads')">Baixar sincronizador de pastas</button>
      </div>
    </section>
    <section class="panel panel-body">
      <h2>Protocolos de captura</h2>
      <form class="form-grid" @submit.prevent="appliedSearch=search.trim()">
        <label>Arquivo, protocolo ou chave de acesso<input v-model="search" type="search" maxlength="240" @search="appliedSearch=search.trim()"></label>
        <div class="actions"><button class="button" :disabled="busy">Buscar</button></div>
      </form>
      <div class="form-grid">
        <label>Estabelecimento<select v-model="target" :disabled="busy"><option value="">Todos</option>
          <option v-for="est in data?.establishments" :key="est" :value="est">{{ taxId(est) }}</option></select></label>
        <label>Origem<select v-model="origin" :disabled="busy"><option value="">Todas</option>
          <option v-for="source in data?.sources" :key="source">{{ source }}</option></select></label>
        <label>Situação<select v-model="status" :disabled="busy"><option value="">Todas</option>
          <option v-for="key in ['fila','concluido','parcial','revisao']" :key="key" :value="key">
            {{ statuses[key] }} ({{ data?.counts[key] || 0 }})</option></select></label>
      </div>
      <p class="hint" v-if="can('fiscal.imports','import') && uploadTarget">Destino do recebimento manual · {{ taxId(uploadTarget) }}</p>
      <div v-if="data?.rows.length" class="table-scroll"><table>
        <thead><tr><th v-if="can('fiscal.imports','export')">Exportar</th><th>Recebido em</th><th>Arquivo</th>
          <th>Estabelecimento</th><th>Origem</th><th>Situação</th></tr></thead>
        <tbody><tr v-for="row in data.rows" :key="row.protocol">
          <td v-if="can('fiscal.imports','export')"><input v-model="checked" type="checkbox" :value="row.protocol"
            :disabled="busy" :aria-label="'Selecionar '+row.filename"></td>
          <td>{{ dateTime(row.created) }}</td><td><button class="button small" :disabled="busy" @click="inspect(row)">{{ row.filename }}</button></td>
          <td>{{ taxId(row.establishment) }}</td><td>{{ row.origin }}<small v-if="row.installation" class="cell-secondary">{{ row.installation }}</small></td><td>{{ statuses[row.state] || row.state }}</td>
        </tr></tbody></table></div>
      <p v-else>{{ loading ? 'Consultando protocolos…' : 'Nenhum protocolo encontrado.' }}</p>
      <div class="actions">
        <button v-if="can('fiscal.imports','export')" class="button" :disabled="!checked.length || busy" @click="archive">Exportar XMLs disponíveis ({{ checked.length }})</button>
        <button v-if="offset" class="button" :disabled="busy || loading" @click="offset-=50">Anterior</button>
        <button v-if="data?.more" class="button" :disabled="busy || loading" @click="offset+=50">Próxima</button>
      </div>
    </section>
    <BaseModal v-if="settings" :title="settings==='sync' ? 'Instalações do sincronizador' : 'Coleta com certificado'" :subtitle="company?.name" @close="settings=''">
      <CompanySyncSettings v-if="settings==='sync'" :key="state.companyId" :company-id="state.companyId"/>
      <ReceptionAutomationSettings v-else :key="state.companyId" :company-id="state.companyId"/>
    </BaseModal>
    <BaseModal v-if="receipt" :title="receipt.filename" :subtitle="receipt.protocol" @close="receipt=null">
      <p>{{ taxId(receipt.establishment) }} · {{ receipt.origin }} · {{ statuses[receipt.state] || receipt.state }}</p>
      <p v-if="receipt.detail">{{ receipt.detail }}</p>
      <p v-if="failure" class="message error" role="alert">{{ failure }}</p>
      <ul><li v-for="f in receipt.files" :key="f.position">
        {{ f.filename }} · {{ statuses[f.state] || f.state }}<span v-if="f.detail"> · {{ f.detail }}</span>
        <button v-if="can('fiscal.imports','export')" class="button small" :disabled="busy" @click="original(f.position)">Baixar arquivo</button>
      </li></ul>
      <template #footer>
        <button v-if="receipt.origin==='NF-Stock' && can('system.integrations')" class="button" @click="receipt=null; navigate('nfstock')">Abrir integração NF-Stock</button>
        <button v-if="receipt.origin!=='NF-Stock' && can('fiscal.imports','import') && ['revisao','parcial'].includes(receipt.state)" class="button" :disabled="busy" @click="retry">Reprocessar</button>
        <button v-if="can('fiscal.imports','export')" class="button" :disabled="busy" @click="original()">Baixar original</button>
        <button class="button" @click="receipt=null">Fechar</button>
      </template>
    </BaseModal>
  </div>
</template>
