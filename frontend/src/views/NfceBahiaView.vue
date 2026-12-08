<script setup>
import {computed,onActivated,onDeactivated,ref,watch} from 'vue';
import NfceMonitorBatches from '../components/NfceMonitorBatches.vue';
import BaseModal from '../components/BaseModal.vue';
import Icon from '../components/Icon.vue';
import {api,can,captureContext,company,navigate,saveDownload,scope,state} from '../lib/workspace';
import {dateTime} from '../lib/format';

const portal='https://dfe-portal.svrs.rs.gov.br/NFCESSL/DownloadXMLDFe';
const edit=computed(()=>can('fiscal.imports','import')), download=computed(()=>can('fiscal.imports','export'));
const period=ref(''),query=ref(''),search=ref(''),offset=ref(0),rows=ref([]),more=ref(false),checked=ref([]);
const nfstockTargets=ref([]), pendingReports=ref([]), monitorKeys=ref([]);
const readyKeys=computed(()=>checked.value.filter(k=>rows.value.some(r=>r.doc===k && r.xml_hash)));
const pendingKeys=computed(()=>checked.value.filter(k=>nfstockTargets.value.includes(k.slice(6,20)) && !readyKeys.value.includes(k)));
const dialog=ref(''),text=ref(''),source=ref('manual'),attachment=ref(''),filePicker=ref(null);
const error=ref(''),notice=ref(''),result=ref(null),busy=ref(false),last=ref(null);
const states={fila:'Na fila',abrindo:'Solicitando',aguardando:'Aguardando retorno',baixando:'Baixando retorno',
  concluida:'Concluída',erro:'Erro na consulta',incerta:'Abertura a conferir'};
const inProgress=computed(()=>['fila','abrindo','aguardando','baixando'].includes(last.value?.state));
let active=false,generation=0,timer;
function validMonth(){return period.value?.length===7 && period.value.slice(0,4)===state.period.slice(0,4);}
function endpoint(path=''){return scope('/fiscal-sources'+path);}
function current(seq){return active && seq===generation;}
async function refresh(seq=generation) {
  if(!active || !state.companyId || !validMonth()) return;
  const params=new URLSearchParams({source:'svrs',period:period.value,q:query.value,offset:offset.value});
  if(current(seq) && can('fiscal.assessments')){
    const status=await api(endpoint('/svrs/receita'));
    if(current(seq)) last.value=status.last;
  }
  if(!current(seq)) return;
  const list=await api(endpoint('?'+params));
  if(current(seq)){
    rows.value=list.rows;more.value=list.more;
    checked.value=rows.value.filter(r=>monitorKeys.value.includes(r.doc)).map(r=>r.doc);
  }
}
async function lookupTargets(seq){
  if(!can('system.integrations','create') || !edit.value) return;
  const config=await api(scope('/integrations/nfstock'));
  if(current(seq)) nfstockTargets.value=config.company_enabled && (!config.global_mode || config.global_enabled) ? config.targets : [];
}
async function perform(fn) {
  if(!active || !state.companyId || state.contextBusy || busy.value) return;
  const seq=generation;busy.value=true;error.value='';
  try {await fn(seq);} catch(e){if(current(seq)) error.value=e.message;}
  finally {if(current(seq)) busy.value=false;}
}
function reset() {
  ++generation;rows.value=[];checked.value=[];monitorKeys.value=[];more.value=false;offset.value=0;last.value=null;
  dialog.value='';attachment.value='';pendingReports.value=[];result.value=null;error.value='';notice.value='';busy.value=false;
}
function activate(){
  reset();nfstockTargets.value=[];period.value=state.period;query.value='';search.value='';
  perform(async seq=>{await refresh(seq);if(current(seq)) await lookupTargets(seq);});
}
onActivated(()=>{active=true;activate();timer=setInterval(()=>{if(inProgress.value && !dialog.value) perform(refresh);},8000);});
onDeactivated(()=>{active=false;clearInterval(timer);reset();});
watch(()=>[state.companyId,state.period,state.contextBusy,state.session?.user?.id],()=>{if(active) activate();});
function applyFilters(){reset();query.value=search.value.trim();if(validMonth()) perform(refresh);else error.value='Selecione um mês do exercício ativo.';}
function page(delta){offset.value+=delta;checked.value=[];perform(refresh);}
function selectForMonitor(key,selected){
  if(!selected) monitorKeys.value=monitorKeys.value.filter(k=>k!==key);
  else if(!monitorKeys.value.includes(key)) monitorKeys.value.push(key);
}
function enter(mode){source.value=mode;text.value='';result.value=null;error.value='';dialog.value='keys';}
async function readTxt(event){
  const file=event.target.files?.[0],seq=generation;
  if(!file)return;
  if(file.size>1048576){error.value='Divida o TXT em arquivos de até 1 MiB.';text.value='';return;}
  try {const value=await file.text();if(current(seq) && dialog.value==='keys') text.value=value;}
  catch{if(current(seq)) error.value='Não foi possível ler o TXT.';}
}
function add(){
  perform(async seq=>{
    const r=await api(endpoint('/svrs-keys'),{method:'POST',context:captureContext(),body:{period:period.value,source:source.value,text:text.value}});
    if(!current(seq))return;
    result.value=r;text.value='';offset.value=0;
    notice.value=r.added+' vínculo(s) registrado(s) · '+r.duplicates+' já cadastrado(s) · '+r.invalid_count+' inválido(s).';
    if(!r.invalid_count && r.months.length===1) period.value=r.months[0];
    if(!r.invalid_count) dialog.value='';
    if(r.months.length) notice.value+=' Competências: '+r.months.join(', ')+'.';
    await refresh(seq);
  });
}
function consult(){
  perform(async seq=>{
    const r=await api(scope('/assisted/requests'),{method:'POST',context:captureContext(),body:{env:'beta-producao',kind:'debito'}});
    if(!current(seq))return;
    notice.value='Consulta de débitos CBS nº '+r.id+' na fila. As referências recebidas aparecem na competência correspondente.';
    await refresh(seq);
  });
}
function choose(row){attachment.value=row.doc;filePicker.value.value='';filePicker.value.click();}
function attach(event){
  const file=event.target.files?.[0],key=attachment.value;
  if(!file||!key)return;
  perform(async seq=>{
    await api(endpoint('/svrs/'+key+'?period='+period.value),{method:'POST',context:captureContext(),body:file});
    if(current(seq)){notice.value='XML vinculado à NFC-e e disponível para download.';await refresh(seq);}
  });
}
function getFile(key){
  const multi=!key,params=new URLSearchParams({period:period.value});
  if(multi)params.set('keys',readyKeys.value.join(','));
  const path=multi?'/svrs/originais':'/svrs/'+key+'/original';
  perform(async seq=>{
    const file=await api(endpoint(path+'?'+params),{responseType:'blob',context:captureContext()});
    if(current(seq)) saveDownload(file,multi?'nfce-ba-'+period.value+'.zip':key+'.xml');
  });
}
function fetchSelected(){
  perform(async seq=>{
    pendingReports.value=[];
    for(const key of [...pendingKeys.value]){
      if(!current(seq)) return;
      try{
        const result=await api(endpoint('/svrs/'+key+'/nfstock?period='+period.value),{method:'POST',context:captureContext()});
        if(current(seq)) pendingReports.value.push({key,message:result.state==='available'?'XML já disponível':'XML encaminhado para conferência'});
      }catch(e){
        if(current(seq)) pendingReports.value.push({key,message:e.message});
        if([401,403,409,429,502,504].includes(e.status)) break;
      }
    }
    if(current(seq)) await refresh(seq);
  });
}
async function copy(value){try{await navigator.clipboard.writeText(value);notice.value='Chave copiada.';}
  catch{error.value='Selecione a chave na lista para copiá-la.';}}
</script>

<template>
  <div class="view nfce-ba">
    <header class="view-heading"><div><h1>NFC-e BA / SVRS</h1><p>{{company?.code}} · {{company?.name}}</p></div>
      <a class="button" :href="portal" target="_blank" rel="noopener noreferrer"><Icon name="external" :size="15"/>Abrir download na SVRS</a>
    </header>
    <section class="panel panel-body receipt" aria-label="Captação de chaves">
      <div><h2>Captação de chaves</h2><p class="muted">NFC-e emitidas pelos estabelecimentos baianos da empresa.</p></div>
      <div class="actions"><template v-if="edit"><button class="button" :disabled="busy" @click="enter('manual')">Digitar chaves</button>
        <button class="button" :disabled="busy" @click="enter('txt')">Importar TXT</button></template>
        <button v-if="can('fiscal.assessments','create')" class="button primary" :disabled="busy || inProgress" @click="consult">Buscar na Receita</button></div>
      <div v-if="can('fiscal.assessments')" class="rfb"><strong>Apuração Assistida da Receita · CBS</strong>
        <span>{{last ? (states[last.state] || last.state)+' · '+dateTime(last.created) : 'Sem consulta registrada'}}</span>
        <span v-if="last?.detail">{{last.detail}}</span><small>A consulta usa a credencial da empresa. O mês abaixo filtra as referências já recebidas.</small></div>
    </section>
    <p v-if="error && !dialog" role="alert" class="message error">{{error}}</p>
    <p v-if="notice && !dialog" role="status" class="message info">{{notice}}</p>
    <section class="panel">
      <div class="panel-heading"><h2>Fila de NFC-e</h2>
        <button class="button" :disabled="busy" @click="perform(refresh)"><Icon name="refresh" :size="15"/>Atualizar</button></div>
      <form class="filters" @submit.prevent="applyFilters">
        <label>Competência<input type="month" v-model="period" :min="state.period.slice(0,4)+'-01'" :max="state.period.slice(0,4)+'-12'" :disabled="busy" required @change="applyFilters"></label>
        <label>Número ou chave<input v-model="search" maxlength="64" type="search"></label>
        <button class="button" :disabled="busy">Filtrar</button>
        <button v-if="download" type="button" class="button" :disabled="busy || !readyKeys.length" @click="getFile()">Baixar XMLs em ZIP ({{readyKeys.length}})</button>
        <button v-if="nfstockTargets.length" type="button" class="button" :disabled="busy || !pendingKeys.length" @click="fetchSelected">Obter XMLs pelo NF-Stock ({{pendingKeys.length}})</button>
      </form>
      <details v-if="pendingReports.length" class="filters" open><summary>Resultado da busca de XMLs</summary>
        <ul><li v-for="item in pendingReports" :key="item.key">{{item.key}} · {{item.message}}</li></ul></details>
      <div class="table-scroll"><table><thead><tr><th v-if="download || edit">Seleção</th><th>NFC-e / chave</th><th>Origem da chave</th><th>XML</th><th>Ações</th></tr></thead>
        <tbody><tr v-for="r in rows" :key="r.doc">
          <td v-if="download || edit"><input type="checkbox" v-model="checked" :value="r.doc" @change="selectForMonitor(r.doc,$event.target.checked)" :disabled="busy || (!edit && (!download || !r.xml_hash))" :aria-label="'Selecionar nota '+r.number"></td>
          <td class="note-number"><strong>{{r.number}}</strong><small class="key">{{r.doc}}</small></td>
          <td data-label="Origem">{{[r.from_receita && 'Receita Federal',r.entered_via==='txt' && 'TXT',r.entered_via==='manual' && 'Digitação'].filter(Boolean).join(' · ') || 'Acervo fiscal'}}</td>
          <td data-label="XML">{{r.xml_hash?'Disponível':'A obter'}}<small v-if="r.cancelled">Cancelamento recebido</small></td>
          <td><div class="actions"><button class="button small" @click="copy(r.doc)">Copiar chave</button>
            <button v-if="r.xml_hash && download" class="button small" :disabled="busy" @click="getFile(r.doc)">Baixar XML</button>
            <button v-if="!r.xml_hash && edit" class="button small" :disabled="busy" @click="choose(r)">Anexar XML</button></div></td>
        </tr><tr v-if="!rows.length"><td :colspan="download || edit ? 5 : 4">{{busy?'Carregando…':'Nenhuma NFC-e na fila desta competência.'}}</td></tr></tbody></table></div>
      <div class="footer"><small>Para chaves sem XML, abra o portal da SVRS, conclua a autenticação solicitada e anexe o arquivo obtido.</small>
        <div class="actions"><button class="button small" :disabled="busy || !offset" @click="page(-10)">Anterior</button>
          <span>Página {{1+offset/10}}</span><button class="button small" :disabled="busy || !more" @click="page(10)">Próxima</button></div></div>
      <input ref="filePicker" type="file" accept=".xml,application/xml,text/xml" hidden @change="attach">
    </section>
    <NfceMonitorBatches :period="period" :search="query" :keys="monitorKeys" @archived="perform(refresh)"/>
    <button class="button" @click="navigate('imports')">Abrir importações fiscais</button>
    <BaseModal v-if="dialog==='keys'" :title="source==='txt'?'Importar chaves de TXT':'Digitar chaves de NFC-e'" :subtitle="company?.name" @close="dialog=''">
      <form id="nfce-ba-keys" class="entry" @submit.prevent="add">
        <label v-if="source==='txt'">Arquivo TXT<input type="file" accept=".txt,text/plain" @change="readTxt"></label>
        <label>Chaves de acesso<textarea v-model="text" rows="7" required placeholder="Uma chave por linha"/></label>
        <small>Separe por linha, vírgula ou ponto e vírgula. Cada chave entra na fila do mês de emissão.</small>
        <p v-if="error" role="alert" class="message error">{{error}}</p>
        <div v-if="result"><p>{{notice}}</p><ul><li v-for="(issue,i) in result.errors" :key="i">Linha {{issue.line}} · {{issue.reason}}</li></ul>
          <small v-if="result.invalid_count>result.errors.length">Exibindo as primeiras {{result.errors.length}} ocorrências.</small></div>
      </form>
      <template #footer><button class="button" @click="dialog=''">Fechar</button>
        <button form="nfce-ba-keys" class="button primary" :disabled="busy || !text.trim()">Adicionar à fila</button></template>
    </BaseModal>
  </div>
</template>

<style scoped>
.nfce-ba h2,.receipt p {margin:0}
.receipt,.footer,.filters,.rfb,.receipt .actions {display:flex;align-items:center;gap:.75rem;flex-wrap:wrap}
.receipt,.footer {justify-content:space-between}
.rfb {width:100%;border-top:1px solid var(--line);padding-top:.8rem;font-size:.84rem}
.rfb small {flex-basis:100%}
.filters,.footer {padding:.9rem 1rem}.filters {align-items:end}
.entry {display:grid;gap:.75rem}.entry ul {max-height:12rem;overflow:auto}
.key {display:block;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.nfce-ba td small {display:block}.nfce-ba .actions {flex-wrap:wrap}
@media(max-width:650px){.filters label{flex:1 1 11rem}.nfce-ba .view-heading{align-items:flex-start}.receipt .actions{width:100%}.key{max-width:14rem;min-width:9rem}}
@media(max-width:650px){
  .nfce-ba table,.nfce-ba tbody{display:block;min-width:0}
  .nfce-ba thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
  .nfce-ba tbody tr{display:grid;grid-template-columns:auto minmax(0,1fr);gap:.35rem .6rem;padding:.75rem;border-top:1px solid var(--line)}
  .nfce-ba td{border:0;padding:0;grid-column:1/-1}
  .nfce-ba td:has(input[type=checkbox]){grid-column:1}.nfce-ba td:has(input[type=checkbox])+.note-number{grid-column:2}
  .nfce-ba .key{max-width:100%;white-space:normal}
  .nfce-ba td[data-label]::before{content:attr(data-label) ' · ';color:var(--muted)}
}
</style>
