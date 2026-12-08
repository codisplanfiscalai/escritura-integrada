<script setup>
import {batchSelection, selectedEstablishments} from "../nfceBatchSelection.js";
import {computed,onActivated,onBeforeUnmount,onDeactivated,onMounted,ref,watch} from 'vue';
import BaseModal from './BaseModal.vue';
import {api,can,captureContext,contextMatches,saveDownload,scope,state} from '../lib/workspace';
import {dateTime} from '../lib/format';
const props=defineProps({period:String,search:String,keys:{type:Array,default:()=>[]}});
const emit=defineEmits(['archived']);
const canImport=computed(()=>can('fiscal.imports','import')),canExport=computed(()=>can('fiscal.imports','export'));
const monitors=ref([]),batches=ref([]),batch=ref(null),items=ref([]),next=ref(null),nextBatch=ref(null);
const target=ref(''),choices=ref({}),mode=ref('keys'),dialog=ref(''),busy=ref(false),error=ref('');
const failed=ref([]),destination=ref(''),exported=ref(null),page=ref(''),historyPage=ref('');
const message=ref(''),created=ref([]),nonce=new Map();
let generation=0,active=false,timer,reading=false,detailGeneration=0,abort;
const units=computed(()=>[...new Set(monitors.value.map(x=>x.establishment))]);
const groups=computed(()=>mode.value==='all_pending'?[target.value].filter(Boolean):selectedEstablishments(props.keys));
const resultNames={pending:'Pendente',available:'Disponível',already_available:'Já arquivado',failed:'Falha',canceled:'Cancelado'};
const states={pending:'Na fila',leased:'Reservado',downloading:'Consultando a SVRS',downloaded:'Baixado no computador',
 awaiting_receipt:'Aguardando confirmação no acervo',waiting_retry:'Aguardando nova tentativa',awaiting_interaction:'Aguardando intervenção',
 blocked:'Bloqueado',available:'Disponível no Escritura',not_found:'Não encontrado',failed:'Falha',canceled:'Cancelado'};
function endpoint(s=''){return scope('/fiscal-sources/svrs-batches'+s);}
function guard(){
 const seq=generation,ctx=captureContext(),user=state.session?.user?.id;
 return ()=>active && seq===generation && contextMatches(ctx) && user===state.session?.user?.id;
}
function request(path,options={}){return api(path,{context:captureContext(),signal:abort?.signal,...options});}
function invalidate(){
 generation++;detailGeneration++;abort?.abort();abort=new AbortController();reading=false;busy.value=false;
 dialog.value='';batch.value=null;items.value=[];batches.value=[];monitors.value=[];choices.value={};target.value='';
 error.value='';message.value='';created.value=[];exported.value=null;page.value='';historyPage.value='';failed.value=[];nonce.clear();
}
async function detail(id,ok=guard()){
 const seq=++detailGeneration,path=endpoint('/'+id),query=page.value?'?cursor='+page.value:'';
 const [b,list]=await Promise.all([request(path),request(path+'/items'+query)]);
 if(!ok() || seq!==detailGeneration)return;
 if(batch.value?.id===id && b.counts.available>batch.value.counts.available)emit('archived');
 batch.value=b;items.value=list.items;next.value=list.next_cursor;
 if(exported.value?.batch_id===id && ['pending','building'].includes(exported.value.state)){
   const exp=await request(path+'/exports/'+exported.value.id);
   if(ok() && seq===detailGeneration)exported.value=exp;
 }
}
async function refresh(){
 if(!active || reading || !state.companyId || !/^\d{4}-\d{2}$/.test(props.period) || !can('fiscal.imports'))return;
 const ok=guard();reading=true;
 try{
   const params=new URLSearchParams({period:props.period,...(historyPage.value?{cursor:historyPage.value}:{})});
   const [list,stations]=await Promise.all([request(endpoint('?'+params)),request(scope('/fiscal-sources/svrs-monitors'))]);
   if(!ok())return;
   batches.value=list.items;nextBatch.value=list.next_cursor;monitors.value=stations.items;
   if(!target.value)target.value=units.value[0]||'';
   if(batch.value)await detail(batch.value.id,ok);
 } catch(e){if(ok())error.value=e.message;} finally {if(ok())reading=false;}
}
function activate(){if(active)return;active=true;invalidate();refresh();timer=setInterval(()=>{if(!busy.value)refresh();},8000);}
function deactivate(){if(!active)return;active=false;clearInterval(timer);invalidate();}
onMounted(activate);onActivated(activate);onDeactivated(deactivate);onBeforeUnmount(deactivate);
watch(()=>[props.period,props.search,state.companyId,state.period,state.module,state.session?.user?.id],()=>{invalidate();if(active)refresh();});
async function operation(fn){
 if(busy.value||state.contextBusy)return;
 const ok=guard();busy.value=true;error.value='';message.value='';
 try{await fn(ok);}catch(e){if(ok())error.value=e.message;}finally{if(ok())busy.value=false;}
}
function selectBatch(id){page.value='';failed.value=[];exported.value=null;operation(ok=>detail(id,ok));}
function open(){created.value=[];mode.value=props.keys.length?'keys':'all_pending';dialog.value='create';error.value='';}
function station(unit){return choices.value[unit]||monitors.value.find(m=>m.establishment===unit && m.enabled && m.compatible)?.id||'';}
function mutation(path,body){
 const key=JSON.stringify([path,body]);
 if(!nonce.has(key))nonce.set(key,crypto.randomUUID());
 return request(path,{method:'POST',headers:{'Idempotency-Key':nonce.get(key)},body});
}
function create(){operation(async ok=>{
 const done=[];
 for(const est of groups.value){
   if(!ok())return;
   const selection=batchSelection(mode.value,props.keys,est,props.search);
   const body={period:props.period,establishment:est,installation_id:station(est),environment:'production',selection};
   const result=await mutation(endpoint(),body);
   if(!ok())return;
   done.push(result.batch.id);
   if(!created.value.some(b=>b.id===result.batch.id))created.value.push({id:result.batch.id,establishment:est,total:result.batch.counts.total});
   message.value=done.length+' lote(s) registrado(s).';
 }
 if(!ok())return;
 dialog.value='';nonce.clear();await refresh();
 if(ok() && done.length){page.value='';await detail(done[0],ok);}
});}
function change(action,extras={}){operation(async ok=>{
 const b=batch.value;
 const changed=await mutation(endpoint('/'+b.id+'/actions'),{action,version:b.version,...extras});
 if(!ok())return;
 batch.value=changed;dialog.value='';failed.value=[];await refresh();
});}
function prepare(){operation(async ok=>{
 const b=batch.value;
 const result=await mutation(endpoint('/'+b.id+'/exports'),{batch_version:b.version,include_manifest:true});
 if(ok()){exported.value=result;nonce.delete(JSON.stringify([endpoint('/'+b.id+'/exports'),{batch_version:b.version,include_manifest:true}]));}
});}
function download(path,name){operation(async ok=>{const blob=await request(path,{responseType:'blob'});if(ok())saveDownload(blob,name);});}
function paginate(cursor){page.value=cursor||'';failed.value=[];operation(ok=>detail(batch.value.id,ok));}
</script>
<template>
<section class="panel panel-body lotes" aria-label="Coleta de NFC-e pelo Monitor">
 <div class="actions"><h2>Coleta pelo Monitor</h2><button v-if="canImport" class="button primary" :disabled="busy" @click="open">Obter pelo Monitor</button></div>
 <p v-if="error" role="alert" class="message error">{{error}}</p><p v-if="message" role="status">{{message}}</p>
 <ul v-if="created.length>1 || (created.length && error)"><li v-for="b in created" :key="b.id"><button class="button small" @click="selectBatch(b.id)">{{b.establishment}} · {{b.total}} chave(s)</button></li></ul>
 <div v-if="batches.length" class="actions"><label>Lote da competência<select :value="batch?.id||''" :disabled="busy" @change="selectBatch($event.target.value)">
  <option disabled value="">Selecionar lote</option><option v-for="b in batches" :key="b.id" :value="b.id">{{dateTime(b.created_at)}} · {{b.establishment}} · {{b.counts.total}} chave(s)</option>
 </select></label><button v-if="historyPage || nextBatch" class="button" @click="historyPage=nextBatch||'';refresh()">{{nextBatch?'Mais lotes':'Primeiros lotes'}}</button></div>
 <p v-else class="muted">Nenhum lote registrado nesta competência.</p>
 <template v-if="batch"><p role="status">{{batch.establishment}} · {{batch.period}} · {{({active:'Ativo',paused:'Pausado',canceled:'Cancelado'})[batch.control]}} · {{dateTime(batch.updated_at)}}</p>
  <p v-if="batch.counts.pending && monitors.find(m=>m.id===batch.requested_installation_id)?.reason">{{monitors.find(m=>m.id===batch.requested_installation_id).reason}}</p>
  <p>Total {{batch.counts.total}} · Pendentes {{batch.counts.pending}} · Recebidos {{batch.counts.available}} · Já arquivados {{batch.counts.already_available}} · Falhas {{batch.counts.failed}} · Cancelados {{batch.counts.canceled}}</p>
  <div class="actions" v-if="canImport && batch.control!=='canceled'">
   <button v-if="batch.counts.pending" class="button" :disabled="busy" @click="change(batch.control==='paused'?'resume':'pause')">{{batch.control==='paused'?'Retomar':'Pausar'}}</button>
   <button v-if="(items.some(i=>['blocked','awaiting_interaction'].includes(i.task.state)) || monitors.some(m=>m.id===batch.requested_installation_id && m.validation_blocked)) && batch.control==='active'" class="button" :disabled="busy" @click="change('resume')">Retomar pendências</button>
   <button v-if="batch.counts.failed" class="button" :disabled="busy" @click="change('retry_failed',failed.length?{task_ids:failed}:{})">{{failed.length?'Repetir falhas selecionadas':'Repetir todas as falhas'}}</button>
   <button v-if="batch.counts.pending" class="button" :disabled="busy" @click="destination='';dialog='reassign'">Trocar instalação</button>
   <button v-if="batch.counts.pending" class="button" :disabled="busy" @click="dialog='cancel'">Cancelar coleta</button>
  </div>
  <div class="table-scroll"><table><thead><tr><th>Chave</th><th>Resultado</th><th>Instalação efetiva</th><th>Próxima tentativa</th></tr></thead><tbody>
   <tr v-for="i in items" :key="i.task.id"><td><label><input v-if="canImport && i.result==='failed'" type="checkbox" v-model="failed" :value="i.task.id">{{i.task.access_key}}</label></td>
    <td>{{i.result==='pending'?states[i.task.state]:resultNames[i.result]}}<small v-if="i.task.last_error">{{i.task.last_error.detail}}</small>
     <button v-if="canExport && ['available','already_available'].includes(i.result)" class="button small" @click="download(endpoint('/'+batch.id+'/items/'+i.task.id+'/original'),i.task.access_key+'.xml')">Baixar XML</button></td>
    <td>{{monitors.find(m=>m.id===i.effective_installation_id)?.name||i.effective_installation_id}}<small v-if="i.effective_installation_id!==i.requested_installation_id">Solicitada {{monitors.find(m=>m.id===i.requested_installation_id)?.name||i.requested_installation_id}}</small></td>
    <td>{{i.task.next_attempt_at?dateTime(i.task.next_attempt_at):'—'}}</td></tr>
  </tbody></table></div>
  <div class="actions"><button v-if="page" class="button" :disabled="busy" @click="paginate('')">Primeira página</button><button v-if="next" class="button" :disabled="busy" @click="paginate(next)">Próxima página</button>
   <template v-if="canExport"><button class="button" :disabled="busy" @click="prepare">Exportar lote em ZIP</button>
    <button class="button" :disabled="busy" @click="download(endpoint('/'+batch.id+'/manifest?format=csv'),'manifesto.csv')">Baixar manifesto</button></template></div>
  <div v-if="canExport && exported" role="status"><span>{{({pending:'Exportação na fila',building:'Preparando arquivos',ready:'Exportação disponível',failed:exported.detail,expired:'Exportação expirada'})[exported.state]}}</span>
   <button v-for="p in exported.parts" :key="p.part" class="button" @click="download(endpoint('/'+batch.id+'/exports/'+exported.id+'/parts/'+p.part),p.filename)">Baixar parte {{p.part}} · {{p.file_count}} XML(s)</button></div>
 </template>
 <BaseModal v-if="dialog" :title="dialog==='create'?'Obter NFC-e pelo Monitor':dialog==='reassign'?'Trocar instalação':'Cancelar coleta'" @close="dialog=''">
  <template v-if="dialog==='create'"><label>Seleção<select v-model="mode"><option value="keys" :disabled="!keys.length">Chaves selecionadas ({{keys.length}})</option><option value="all_pending">Todos os pendentes do estabelecimento e filtro</option></select></label>
   <label v-if="mode==='all_pending'">Estabelecimento<select v-model="target"><option v-for="u in units" :key="u">{{u}}</option></select></label>
   <label v-for="est in groups" :key="est">Monitor · {{est}}<select :value="station(est)" @change="choices[est]=$event.target.value"><option value="">Selecionar instalação</option>
    <option v-for="m in monitors.filter(x=>x.establishment===est)" :key="m.id" :value="m.id" :disabled="!m.enabled||!m.compatible">{{m.name}} · {{m.reason||'Disponível'}}</option></select></label>
   <p v-if="!monitors.length">Nenhum Monitor vinculado à empresa.</p>
   <small v-for="m in monitors.filter(x=>groups.includes(x.establishment))" :key="m.id">{{m.name}} · {{m.reason||'Disponível'}} · {{m.seen?dateTime(new Date(m.seen*1000).toISOString()):'Sem comunicação registrada'}}</small>
  </template>
  <label v-else-if="dialog==='reassign'">Instalação<select v-model="destination"><option value="">Selecionar</option><option v-for="m in monitors.filter(x=>x.establishment===batch.establishment&&x.enabled&&x.compatible)" :key="m.id" :value="m.id">{{m.name}}</option></select></label>
  <p v-else>Interromper as chaves pendentes deste lote? Os XMLs já recebidos ficam no acervo.</p>
  <p v-if="error" role="alert" class="message error">{{error}}</p>
  <template #footer><button class="button" @click="dialog=''">Voltar</button><button v-if="dialog==='create'" class="button primary" :disabled="busy||!groups.length||groups.some(u=>!station(u))" @click="create">Iniciar coleta</button>
   <button v-else-if="dialog==='reassign'" class="button primary" :disabled="busy||!destination" @click="change('reassign',{installation_id:destination})">Confirmar instalação</button>
   <button v-else class="button" :disabled="busy" @click="change('cancel')">Confirmar cancelamento</button></template>
 </BaseModal>
</section>
</template>
<style scoped>.lotes{display:grid;gap:.65rem}.lotes h2,.lotes p{margin:0}.lotes .actions{display:flex;flex-wrap:wrap;align-items:center;gap:.55rem}.lotes td{overflow-wrap:anywhere}.lotes small,.lotes label{display:block}.lotes select{max-width:100%}</style>
