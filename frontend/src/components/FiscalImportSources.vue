<script setup>
import {computed,ref,watch} from 'vue';
import {api,can,captureContext,navigate,scope,state} from '../lib/workspace';
const props=defineProps({source:String});
const emit=defineEmits(['prepared','update:source']);
const methods=[['file','Arquivo'],['all','Todo o acervo'],['dfe','DF-e'],['adn','NFS-e / ADN'],['nfstock','NF-Stock'],['monitor','Monitor e ERP'],['svrs','NFC-e BA / SVRS']];
const routes={dfe:'dfe',adn:'nfse-national',nfstock:'nfstock'};
const rows=ref([]),keys=ref([]),offset=ref(0),size=ref(30),more=ref(false),term=ref(''),query=ref('');
const busy=ref(false), error=ref(''), notice=ref(''), attachment=ref(''), picker=ref(null);
const allowed=computed(()=>can('fiscal.imports','import'));
const eligible=r=>r.xml_hash && !r.already_booked && !r.cancelled && !r.service_event;
let generation=0;
async function load(){
  const seq=++generation;
  keys.value=[];rows.value=[];error.value='';notice.value='';attachment.value='';more.value=false;busy.value=false;
  if(!state.companyId || props.source==='file')return;
  busy.value=true;
  try{
    const r=await api(scope('/fiscal-sources?'+new URLSearchParams({period:state.period,source:props.source,q:query.value,offset:offset.value})));
    if(seq===generation){rows.value=r.rows;size.value=r.size;more.value=r.more;}
  }catch(e){if(seq===generation)error.value=e.message;}finally{if(seq===generation)busy.value=false;}
}
watch(()=>[state.companyId,state.period,props.source],()=>{offset.value=0;term.value='';query.value='';load();},{immediate:true});
function page(delta){offset.value+=delta;load();}
function search(){offset.value=0;query.value=term.value.trim();load();}
async function prepare(){
  const seq=generation;busy.value=true;error.value='';
  try{const r=await api(scope('/fiscal-sources/preview'),{method:'POST',context:captureContext(),body:{period:state.period,source:props.source,keys:keys.value}});
    if(seq===generation)emit('prepared',r);}
  catch(e){if(seq===generation)error.value=e.message;}finally{if(seq===generation)busy.value=false;}
}
async function copy(key){try{await navigator.clipboard.writeText(key);notice.value='Chave copiada.';}catch{error.value='Selecione a chave na lista e copie.';}}
async function upload(event){
  const f=event.target.files?.[0], key=attachment.value, seq=generation;event.target.value='';if(!f||!key)return;
  busy.value=true;error.value='';
  try{await api(scope('/fiscal-sources/svrs/'+key+'?period='+state.period),{method:'POST',context:captureContext(),body:f});
    if(seq===generation){await load();notice.value='XML vinculado à chave e disponível na conferência.';}}
  catch(e){if(seq===generation)error.value=e.message;}finally{if(seq===generation)busy.value=false;}
}
</script>
<template>
  <section class="sources"><label>Origem da importação<select :value="source" @change="emit('update:source',$event.target.value)"><option v-for="[id,name] in methods" :key="id" :value="id">{{name}}</option></select></label>
    <template v-if="source!=='file'">
      <div class="panel"><div class="panel-heading"><h2>{{methods.find(m=>m[0]===source)?.[1]}}</h2>
        <a v-if="source==='svrs'" class="button outline" href="https://dfe-portal.svrs.rs.gov.br/NFCESSL/DownloadXMLDFe" target="_blank" rel="noopener noreferrer">Abrir download oficial da SVRS ↗</a>
        <button v-if="routes[source] && (source!=='nfstock'||can('system.integrations'))" class="button" @click="navigate(routes[source])">Abrir {{methods.find(m=>m[0]===source)[1]}}</button></div>
        <div class="panel-body"><p v-if="source==='svrs'">Chaves de NFC-e emitidas por estabelecimentos baianos desta empresa, em grupos de 10. Copie a chave, autentique-se no portal e anexe o XML autorizado. Arquivos recebidos pelo Monitor também aparecem ao atualizar.</p>
          <form class="actions" @submit.prevent="search"><label>Documento<input v-model="term" type="search" maxlength="64" placeholder="Número ou chave"></label><button class="button" :disabled="busy">Pesquisar</button><button class="button" type="button" :disabled="busy" @click="load">Atualizar</button></form>
        </div>
        <p v-if="error" class="message error" role="alert">{{error}}</p><p v-if="notice" class="message success" role="status">{{notice}}</p>
        <input v-if="source==='svrs' && allowed" ref="picker" type="file" hidden accept=".xml,application/xml,text/xml" @change="upload">
        <div class="table-scroll"><table><thead><tr><th>Seleção</th><th>Documento / chave</th><th>Situação</th><th v-if="source==='svrs'">XML</th></tr></thead>
          <tbody><tr v-for="r in rows" :key="r.doc"><td><input type="checkbox" v-model="keys" :value="r.doc" :aria-label="'Selecionar '+(r.number||r.doc)" :disabled="!allowed || busy || !eligible(r)"></td>
            <td><strong>{{r.number || 'Referência fiscal'}}</strong><br><code>{{r.doc}}</code></td><td>{{r.cancelled?'Cancelado':r.service_event?'Evento em revisão':r.already_booked?'Escriturado':r.xml_hash?'XML disponível':'Aguardando XML'}}</td>
            <td v-if="source==='svrs'"><button class="button small" @click="copy(r.doc)">Copiar chave</button> <button v-if="allowed && !r.xml_hash" :disabled="busy" class="button small" @click="attachment=r.doc;picker.click()">Anexar XML</button></td></tr>
            <tr v-if="!rows.length"><td :colspan="source==='svrs'?4:3">{{busy?'Carregando…':'Nenhum documento nesta origem e competência.'}}</td></tr></tbody></table></div>
        <div class="panel-body actions"><button class="button small" :disabled="busy||!offset" @click="page(-size)">Anterior</button><button class="button small" :disabled="busy||!more" @click="page(size)">Próxima</button>
          <button v-if="allowed" class="button primary" :disabled="busy||!keys.length" @click="prepare">Revisar para escrituração ({{keys.length}})</button></div>
      </div>
    </template>
  </section>
</template>
<style scoped>.sources{display:grid;gap:12px;margin-bottom:16px}.sources>label{max-width:320px}.sources code{overflow-wrap:anywhere;white-space:normal}.sources .actions{flex-wrap:wrap;align-items:end}.sources .panel-body{padding:12px 16px}</style>
