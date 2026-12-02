<script setup>
import {computed, ref, watch} from 'vue';
import {api, ask, can, scope} from '../lib/workspace';
const props = defineProps({companyId:Number});
const emit = defineEmits(['busy','dirty']);
const items=ref([]), offset=ref(0), current=ref(null), secret=ref(''), busy=ref(false), error=ref(''), units=ref([]);
const unit=ref(null), expiry=ref(''), rate=ref(''), initial=ref('');
const endpoint=computed(()=>scope('/integrations/credentials',props.companyId));
const draft=computed(()=>JSON.stringify([expiry.value,rate.value,unit.value]));
watch(draft,()=>emit('dirty',current.value!==null && draft.value!==initial.value),{flush:'sync'});
watch(busy,v=>emit('busy',v),{flush:'sync'});
let version=0;
function clear() {current.value=null;secret.value='';emit('dirty',false);}
function localDate(epoch) {
  if (epoch == null) return '';
  const d=new Date(epoch*1000); return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16);
}
async function load() {
  const seq=++version; clear(); busy.value=true; error.value=''; items.value=[];
  try {const rows=await api(endpoint.value+'?offset='+offset.value);if(seq===version)items.value=rows;}
  catch(e){if(seq===version)error.value=e.message;}finally{if(seq===version)busy.value=false;}
}
watch(()=>[props.companyId,offset.value],load,{immediate:true});
async function edit(row) {
  clear(); error.value=''; current.value=row || {}; expiry.value=localDate(row?.expires); rate.value=row?.requests_per_minute??'';
  unit.value=null; initial.value=draft.value;emit('dirty',false);
  if(!row){const seq=version;units.value=[];try{const rows=await api(scope('/masters/establishment',props.companyId));if(seq===version)units.value=rows.filter(r=>r.active);}
    catch(e){if(seq===version)error.value=e.message;}}
}
async function save(){
  const row=current.value, seq=version; busy.value=true;error.value='';
  try {
    const body={requests_per_minute:rate.value===''?null:Number(rate.value)};
    if(!row.id || expiry.value!==localDate(row.expires)) {
      body.expires_in=expiry.value?Math.ceil((new Date(expiry.value).getTime()-Date.now())/1000):null;
      if(expiry.value && !(body.expires_in>0))throw Error('Escolha uma data futura.');
    }
    if(!row.id)Object.assign(body,{scopes:['assisted:ingest'],establishment_id:unit.value});
    const res=await api(endpoint.value+(row.id?'/'+row.id+'/policy':''),{method:'POST',body});
    if(seq===version){await load();secret.value=res.token || '';}
  } catch(e){if(seq===version)error.value=e.message;}finally{if(seq===version)busy.value=false;}
}
async function revoke(row){
  if(!await ask({title:'Revogar credencial?',message:'O cliente deixará de acessar a API com esta chave.',confirmLabel:'Revogar',danger:true}))return;
  const seq=version;busy.value=true;
  try {await api(endpoint.value+'/'+row.id,{method:'DELETE'});if(seq===version)await load();}
  catch(e){if(seq===version)error.value=e.message;}finally{if(seq===version)busy.value=false;}
}
const expired=row=>row.expires!==null && row.expires*1000<=Date.now();
</script>
<template>
  <div class="panel-heading"><h3>Credenciais da API do Escriture</h3>
    <button v-if="can('system.integrations','create') && !current" class="button" :disabled="busy" @click="edit()">Emitir credencial de recepção</button></div>
  <p v-if="error" role="alert" class="message error">{{error}}</p>
  <div v-if="secret" class="message success"><label>Token emitido · copie agora<input readonly :value="secret" @focus="$event.target.select()"></label><button class="button small" @click="secret=''">Ocultar</button></div>
  <form v-if="current" @submit.prevent="save">
    <div class="form-grid">
      <label v-if="!current.id">Estabelecimento<select v-model="unit"><option :value="null">Matriz</option><option v-for="u in units" :key="u.id" :value="u.id">{{u.name}} · {{u.tax_id}}</option></select></label>
      <label>Validade (opcional)<input type="datetime-local" v-model="expiry"><small>Em branco, válida até revogação.</small></label>
      <label>Requisições por minuto (opcional)<input type="number" min="1" step="1" v-model="rate" placeholder="Sem limite"></label>
    </div><div class="actions"><button class="button" type="button" :disabled="busy" @click="clear">Cancelar</button><button class="button primary" :disabled="busy">{{current.id?'Salvar limites':'Emitir credencial'}}</button></div>
  </form>
  <template v-else><div class="table-scroll"><table><thead><tr><th>Credencial / escopos</th><th>Validade</th><th>Requisições/min</th><th>Ações</th></tr></thead>
    <tbody><tr v-for="row in items" :key="row.id"><td><b>{{row.id.slice(0,12)}}</b><br>{{JSON.parse(row.scopes).join(', ')}}</td><td>{{row.revoked?'Revogada':row.expires===null?'Até revogação':(expired(row)?'Expirada · ':'')+new Date(row.expires*1000).toLocaleString('pt-BR')}}</td><td>{{row.requests_per_minute??'Sem limite'}}</td>
      <td><button v-if="!row.revoked && !expired(row) && can('system.integrations','create')" class="button small" @click="edit(row)">Editar limites</button> <button v-if="!row.revoked && can('system.integrations','delete')" class="button small" @click="revoke(row)">Revogar</button></td></tr>
      <tr v-if="!items.length"><td colspan="4">{{busy?'Carregando…':'Nenhuma credencial nesta página.'}}</td></tr></tbody></table></div>
    <div v-if="offset || items.length===100" class="actions"><button class="button small" :disabled="!offset || busy" @click="offset-=100">Anterior</button><button class="button small" :disabled="items.length<100 || busy" @click="offset+=100">Próxima</button></div></template>
</template>
