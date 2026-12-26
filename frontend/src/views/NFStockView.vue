<script setup>
import {computed, onActivated, onDeactivated, ref, watch} from 'vue';
import NFStockOriginals from '../components/NFStockOriginals.vue';
import NFStockArchives from '../components/NFStockArchives.vue';
import SectionTabs from '../components/SectionTabs.vue';
import BaseModal from '../components/BaseModal.vue';
import Icon from '../components/Icon.vue';
import {api, can, captureContext, company, scope, state} from '../lib/workspace';
import {dateTime,taxId} from '../lib/format';

const config=ref(null), target=ref(''), token=ref(''), message=ref(''), error=ref(''), busy=ref(false);
const crm=ref(''), interval=ref(0), selected=ref([]), enabled=ref(false);
const globalConfig=ref(null), globalCrm=ref(''), globalToken=ref(''), globalInterval=ref(60);
const globalEnabled=ref(true), defaultActive=ref(true), globalBusy=ref(false), globalError=ref('');
const admin=computed(()=>state.session?.user?.role==='admin');
const intervals={0:'Somente manual',10:'A cada 10 minutos',15:'A cada 15 minutos',30:'A cada 30 minutos',60:'A cada hora',360:'A cada 6 horas',1440:'A cada 24 horas'};
let globalSequence=0;
async function requestGlobal(save=false) {
  if(!active || !admin.value || globalBusy.value) return;
  const id=++globalSequence;
  globalBusy.value=true; globalError.value='';
  try {
    const data=await api('/nfstock-global',save ? {method:'POST',body:{
      crm:globalCrm.value,token:globalToken.value,interval_minutes:globalInterval.value,enabled:globalEnabled.value,
      default_active:defaultActive.value,revision:globalConfig.value.revision,
    }} : {});
    if(id!==globalSequence || !active) return;
    globalConfig.value=data; globalCrm.value=data.crm; globalInterval.value=data.interval_minutes;
    globalEnabled.value=data.configured ? data.enabled : true; defaultActive.value=data.default_active;
    if(save) {closeDialog(); await request(''); message.value='Parâmetros do escritório salvos.';}
  } catch(e) {if(id===globalSequence) globalError.value=e.message;}
  finally {if(id===globalSequence) globalBusy.value=false;}
}
const tab = ref('operation'), dialog = ref(''), mode = ref('office'), cadence = ref(null);
const tabs = computed(()=>[{id:'operation',label:'Sincronização'},...(can('fiscal.imports','read')?[{id:'originals',label:'Acervo de XMLs'}]:[]),
  {id:'review',label:'Pendências'},{id:'history',label:'Histórico'}]);
function closeDialog() { dialog.value=''; token.value=''; globalToken.value=''; }
function openCompany() { display(config.value); dialog.value='company'; }
function openOffice() { dialog.value='office'; requestGlobal(); }
function saveCompany() {
  const data=config.value;
  const body={targets:selected.value,enabled:enabled.value,credential_mode:mode.value,revision:data.revision};
  if(data.global_mode) body.interval_override=cadence.value;
  else body.interval_minutes=interval.value;
  if(mode.value==='company') Object.assign(body,{crm:crm.value,token:token.value});
  return request('settings',body);
}
const manage=computed(()=>can('system.integrations','create'));
const runAllowed=computed(()=>manage.value && can('fiscal.imports','import'));
let sequence=0, active=false;

const searchMode=ref('full'), rangeStart=ref(''), rangeEnd=ref('');
const selectedJob=computed(()=>config.value?.ranges?.find(j=>j.target===target.value));
const unfinished=computed(()=>selectedJob.value && !['completed','cancelled'].includes(selectedJob.value.state));
const progress=computed(()=>Object.entries(config.value?.states || {}).filter(([,v])=>v.sync));
const collecting=computed(()=>progress.value.some(([,v])=>['queued','running','waiting'].includes(v.sync.state)));
const rangeLabels={queued:'Na fila',running:'Buscando',waiting:'Aguardando liberação',paused:'Interrompida',completed:'Concluída',cancelled:'Cancelada'};
const modelLabels={nfe:'NF-e',nfce:'NFC-e',cte:'CT-e',nfse:'NFS-e'};
function fullYear(){const year=state.period.slice(0,4);rangeStart.value=year+'-01-01';rangeEnd.value=year+'-12-31';}
watch(searchMode,mode=>{rangeStart.value='';rangeEnd.value='';if(mode==='dates') fullYear();});
let timer, polling=false;
async function pollRanges(){
  if(!active || busy.value || polling || dialog.value || (!collecting.value && !config.value?.ranges?.some(j=>['queued','running','waiting'].includes(j.state)))) return;
  const id=sequence,cid=state.companyId;
  polling=true;
  try {
    const result=await api(scope('/integrations/nfstock',cid));
    if(active && id===sequence && cid===state.companyId && config.value){
      config.value.states=result.states;config.value.ranges=result.ranges;config.value.history=result.history;config.value.review=result.review;
    }
  } catch(e) {if(active && id===sequence) error.value=e.message;}
  finally {polling=false;}
}
function synchronize(){
  if(searchMode.value==='full') return request('sync-all',{});
  return searchMode.value==='incremental' ? request('sync',{target:target.value})
    : request('ranges',{target:target.value,mode:searchMode.value,start:rangeStart.value,end:rangeEnd.value});
}
function display(data) {
  config.value=data;
  crm.value=data.crm;
  interval.value=data.interval_minutes; mode.value=data.credential_mode; cadence.value=data.interval_override;
  selected.value=[...data.targets];
  enabled.value=data.company_enabled;
  if(data.global_mode && !data.company_linked && data.default_active) {
    if (!selected.value.length) selected.value=[...data.establishments].slice(0,100);
    enabled.value=selected.value.length > 0;
  }
  if(!data.targets.includes(target.value)) target.value=data.targets[0] || '';
}

async function request(action, body) {
  if(!active || !state.companyId || state.contextBusy) return;
  const id=++sequence, companyId=state.companyId;
  const current=()=>active && id===sequence && companyId===state.companyId;
  busy.value=true;error.value='';message.value='';
  const path=scope('/integrations/nfstock'+(action ? '/'+action : ''),companyId);
  try {
    const response=await api(path, action ? {method:'POST',context:captureContext(),body} : {});
    if(!current()) return;
    if(!action || action==='settings') {
      display(response);
      if(action) { closeDialog(); message.value='Parâmetros da empresa salvos.'; }
    } else if(action==='check') {
      message.value=`Conexão autorizada. ${response.available} registro(s) informado(s) pelo NF-Stock.`;
    } else {
      const updated=await api(scope('/integrations/nfstock',companyId));
      if(!current()) return;
      display(updated);
      if(action.startsWith('ranges')) message.value=rangeLabels[response.state]+' · busca histórica.';
      else if(action==='sync-all') message.value='Sincronização solicitada para os estabelecimentos vinculados. O Escritura continuará em segundo plano.';
      else if(response.state==='continuing') message.value='Sincronização em andamento.';
      else if(action==='reprocess') message.value='Protocolo devolvido à fila de conferência.';
      else if(response.state==='completed') message.value=`Sincronização concluída. ${response.queued} XML(s) encaminhado(s) para conferência.`;
      else error.value=response.detail;
    }
  } catch(e) { if(current()) error.value=e.message; }
  finally { if(current()) busy.value=false; }
}

function reset() {
  ++sequence;closeDialog();tab.value='operation';searchMode.value='full';rangeStart.value='';rangeEnd.value='';
  config.value=null;target.value='';token.value='';message.value='';error.value='';busy.value=false;
  if(active) request('');
}
onActivated(()=>{if(!active){active=true;reset();timer=setInterval(pollRanges,5000);}});
onDeactivated(()=>{active=false;clearInterval(timer);reset();++globalSequence;globalBusy.value=false;globalConfig.value=null;globalToken.value='';});
watch(()=>state.session?.user?.id,()=>{++globalSequence;globalBusy.value=false;globalConfig.value=null;globalToken.value='';});
watch(()=>[state.companyId,state.session?.user?.id,state.contextBusy],reset);
const labels={continuing:'Em andamento',completed:'Concluída',partial:'Parcial',failed:'Falhou'};
</script>

<template>
  <div class="view nfstock">
    <header class="view-heading">
      <div><h1>NF-Stock</h1><p v-if="company">{{ company.code }} · {{ company.name }}</p></div>
      <div class="actions">
        <button class="button" :disabled="busy || !state.companyId" @click="request('')"><Icon name="refresh" :size="15"/>Atualizar</button>
        <button v-if="admin" class="button" @click="openOffice"><Icon name="gear" :size="15"/>Parâmetros do escritório</button>
      </div>
    </header>
    <SectionTabs v-if="state.companyId" id="nfstock" v-model="tab" label="NF-Stock" :tabs="tabs"/>
    <p v-if="!state.companyId" class="message info">Selecione uma empresa com F8 para consultar a integração.</p>
    <p v-if="error && dialog!=='company'" class="message error" role="alert">{{ error }}</p>
    <p v-if="message" class="message info" role="status">{{ message }}</p>
    <div v-if="config" :id="'nfstock-panel-'+tab" role="tabpanel" :aria-labelledby="'nfstock-tab-'+tab">
      <section v-if="tab==='operation'" class="panel panel-body">
        <div class="nfstock-heading"><h2>Conexão da empresa</h2>
          <button v-if="manage" class="button" @click="openCompany"><Icon name="settings" :size="15"/>Parâmetros da empresa</button>
        </div>
        <dl class="nfstock-summary">
          <div><dt>Conta</dt><dd>{{ config.credential_mode==='office' ? 'Escritório' : config.token_configured ? 'Própria da empresa' : 'A configurar' }}</dd></div>
          <div><dt>Situação</dt><dd>{{ !config.company_linked ? 'Aguardando configuração' : !config.company_enabled ? 'Empresa pausada' : config.global_mode && !config.global_enabled ? 'Escritório pausado' : 'Habilitada' }}</dd></div>
          <div><dt>Agendamento</dt><dd>{{ intervals[config.interval_minutes] }}</dd></div>
          <div><dt>Última execução</dt><dd>{{ config.history[0] ? dateTime(config.history[0].started_at) : 'Sem execução' }}</dd></div>
        </dl>
        <p v-if="!config.company_linked" class="hint">Revise os CNPJs nos parâmetros da empresa e salve para iniciar.</p>
        <form v-if="config.targets.length" class="nfstock-operation" @submit.prevent="synchronize">
          <label v-if="searchMode!=='full'">Estabelecimento<select v-model="target" :disabled="busy">
            <option v-for="cnpj in config.targets" :key="cnpj" :value="cnpj">{{ taxId(cnpj) }}</option>
          </select></label>
          <label>Sincronizar<select v-model="searchMode" :disabled="busy">
            <option value="full">Lote recente de todos os CNPJs</option><option value="incremental">Novidades desde o último NSU</option><option value="dates">Período de emissão</option><option value="nsu">Intervalo de NSU</option>
          </select></label>
          <div v-if="searchMode==='incremental'"><small>Último NSU confirmado</small><strong>{{ config.states[target]?.cursor_text || '0' }}</strong></div>
          <template v-else-if="searchMode==='dates'">
            <label>Data inicial<input type="date" v-model="rangeStart" required></label><label>Data final<input type="date" v-model="rangeEnd" :min="rangeStart" required></label>
            <button type="button" class="button small" @click="fullYear">Ano do exercício</button>
          </template>
          <template v-else-if="searchMode==='nsu'"><label>NSU inicial<input v-model.trim="rangeStart" inputmode="numeric" pattern="[0-9]{1,19}" required></label>
            <label>NSU final<input v-model.trim="rangeEnd" inputmode="numeric" pattern="[0-9]{1,19}" required></label></template>
          <div class="actions" v-if="runAllowed && config.company_enabled && (!config.global_mode || config.global_enabled)">
            <button v-if="searchMode!=='full'" type="button" class="button" :disabled="busy || !target" @click="request('check',{target})">Testar conexão</button>
            <button class="button primary" :disabled="busy || !target || (['dates','nsu'].includes(searchMode) && unfinished)">{{searchMode==='full'?'Reconsultar lote recente':searchMode==='incremental'?'Sincronizar novidades':'Sincronizar intervalo'}}</button>
          </div>
        </form>
        <p v-if="searchMode==='full'" class="hint">Reconsulta a API de novidades com NSU zero em todos os estabelecimentos vinculados. O NF-Stock limita esse endpoint aos últimos 90 dias. Para documentos mais antigos, selecione Período de emissão ou Intervalo de NSU.</p>
        <div v-if="progress.length && ['full','incremental'].includes(searchMode)" class="table-scroll"><table>
          <thead><tr><th>Estabelecimento</th><th>Situação</th><th>Registros conferidos no NF-Stock</th><th>XMLs recebidos</th></tr></thead>
          <tbody><tr v-for="[cnpj,item] in progress" :key="cnpj"><td>{{taxId(cnpj)}}</td>
            <td>{{rangeLabels[item.sync.state]}}<small v-if="item.sync.detail" class="cell-secondary">{{item.sync.detail}}</small></td>
            <td>{{item.sync.scanned}}<span v-if="item.sync.available!=null"> de {{item.sync.available}}</span></td>
            <td>{{item.sync.queued}}<small v-if="item.sync.new!=null && item.sync.queued" class="cell-secondary">{{item.sync.new}} novo(s) · {{item.sync.queued-item.sync.new}} já no acervo</small><small v-if="item.sync.ignored" class="cell-secondary">{{item.sync.ignored}} sem XML fiscal</small></td>
          </tr></tbody></table></div>
        <section v-if="selectedJob" class="range-status" aria-label="Andamento da busca histórica">
          <div><strong>{{ selectedJob.mode==='dates'?'Período de emissão':'Intervalo de NSU' }} · {{ selectedJob.start }} a {{ selectedJob.end }}</strong>
            <p>{{ rangeLabels[selectedJob.state] }} · {{ selectedJob.archive_count || 0 }} XML(s) arquivado(s)<span v-if="selectedJob.missing"> · {{selectedJob.missing}} NSU(s) sem documento</span><span v-if="selectedJob.ignored"> · {{selectedJob.ignored}} sem XML fiscal suportado</span></p>
            <small v-if="unfinished">{{selectedJob.mode==='dates' ? modelLabels[selectedJob.model]+' · janela de '+selectedJob.position+' · página '+selectedJob.page : 'NSU '+selectedJob.position}}</small>
            <p v-if="selectedJob.detail">{{selectedJob.detail}}</p>
          </div>
          <a v-if="selectedJob.state==='completed' && selectedJob.archive_count && can('fiscal.imports','export')" download
            class="button" :href="'/api'+scope('/integrations/nfstock/ranges/'+selectedJob.id+'/originals.zip')">Exportar período (.zip)</a>
          <div v-if="runAllowed && unfinished" class="actions">
            <button v-if="selectedJob.state==='paused'" class="button" :disabled="busy" @click="request('ranges/'+selectedJob.id+'/resume',{target})">Retomar busca</button>
            <button class="button" :disabled="busy" @click="request('ranges/'+selectedJob.id+'/cancel',{target})">Cancelar busca</button>
          </div>
        </section>
        <p v-if="searchMode==='incremental'" class="hint">A API de novidades tem cobertura de até 90 dias. Para recuperar períodos anteriores, use a busca histórica, sem alterar o último NSU confirmado.</p>
        <p v-if="['dates','nsu'].includes(searchMode)" class="hint">O Escritura inclui as duas pontas do intervalo e recebe os XMLs em segundo plano, conforme a disponibilidade da conta. A busca por datas aceita vários exercícios.</p>
        <button v-if="can('fiscal.imports','read')" class="button" @click="tab='originals'">Ver XMLs recebidos</button>
      </section>
      <NFStockOriginals v-else-if="tab==='originals'" :key="state.companyId"/>
      <section v-else-if="tab==='review'" class="panel panel-body">
        <h2>Protocolos para revisar</h2>
        <p v-if="!config.review.length">Nenhum protocolo pendente de revisão.</p>
        <ul v-else class="nfstock-review">
          <li v-for="batch in config.review" :key="batch.protocol">
            <div><strong>{{ batch.filename }}</strong><small>{{ taxId(batch.establishment) }} · {{ dateTime(batch.created) }}</small></div>
            <button v-if="runAllowed && config.targets.includes(batch.establishment)" class="button small" :disabled="busy"
              @click="request('reprocess',{protocol:batch.protocol})">Reprocessar</button>
          </li>
        </ul>
      </section>
      <template v-else>
      <NFStockArchives :key="state.companyId"/>
      <section class="panel panel-body">
        <h2>Histórico recente</h2>
        <div class="table-scroll" v-if="config.history.length"><table>
          <thead><tr><th>Execução</th><th>Estabelecimento</th><th>Situação</th><th>XMLs na fila</th><th>NSU confirmado</th></tr></thead>
          <tbody><tr v-for="entry in config.history" :key="entry.id">
            <td>{{ dateTime(entry.started_at) }}</td><td>{{ taxId(entry.target) }}</td>
            <td>{{ labels[entry.state] || entry.state }}<small v-if="entry.detail" class="cell-secondary">{{ entry.detail }}</small></td>
            <td>{{ entry.queued }}</td><td>{{ entry.cursor_after_text || entry.cursor_after }}</td>
          </tr></tbody>
        </table></div>
        <p v-else>Nenhuma sincronização registrada.</p>
      </section>
      </template>
    </div>
    <p v-else-if="busy" role="status">Consultando integração…</p>
    <BaseModal v-if="dialog==='office' && admin" title="Parâmetros do escritório" subtitle="Conexão global com a Alterdata" @close="closeDialog">
      <p v-if="globalError" class="message error" role="alert">{{ globalError }} <button type="button" @click="requestGlobal()">Atualizar parâmetros</button></p>
      <form v-if="globalConfig" id="nfstock-office-form" class="nfstock-form" @submit.prevent="requestGlobal(true)">
        <div class="form-grid">
          <label>Código CRM<input v-model.trim="globalCrm" inputmode="numeric" maxlength="6" pattern="[0-9]{1,6}" required></label>
          <label>Token da conta NF-Stock<input v-model="globalToken" type="password" autocomplete="new-password" :required="!globalConfig.configured" :placeholder="globalConfig.configured ? 'Token cadastrado' : 'Token da Alterdata'"></label>
          <label>Intervalo do escritório<select v-model.number="globalInterval">
            <option v-for="(label,value) in intervals" :key="value" :value="Number(value)">{{ label }}</option>
          </select></label>
        </div>
        <label class="inline-choice"><input type="checkbox" v-model="globalEnabled">Ativar integração do escritório</label>
        <label class="inline-choice"><input type="checkbox" v-model="defaultActive">Pré-marcar novos vínculos por empresa</label>
      </form>
      <p v-else-if="globalBusy" role="status">Carregando parâmetros…</p>
      <template #footer><button class="button" @click="closeDialog">Fechar</button><button class="button primary" form="nfstock-office-form" :disabled="globalBusy || !globalConfig" type="submit">Salvar parâmetros</button></template>
    </BaseModal>
    <BaseModal v-if="dialog==='company' && manage && config" title="Parâmetros da empresa" :subtitle="company?.name" @close="closeDialog">
      <p v-if="error" class="message error" role="alert">{{ error }}</p>
      <form id="nfstock-company-form" class="nfstock-form" @submit.prevent="saveCompany">
        <div class="form-grid">
          <label v-if="config.global_mode">Credencial<select v-model="mode"><option value="office">Usar conta do escritório</option><option value="company">Usar conta da empresa</option></select></label>
          <label v-if="config.global_mode">Agendamento<select v-model="cadence"><option :value="null">Usar intervalo do escritório · {{ intervals[config.office_interval] }}</option>
            <option v-for="(label,value) in intervals" :key="value" :value="Number(value)">{{ label }}</option></select></label>
          <template v-if="mode==='company'">
            <label>Código CRM<input v-model.trim="crm" inputmode="numeric" maxlength="6" pattern="[0-9]{1,6}" required></label>
            <label>Token da empresa<input v-model="token" type="password" autocomplete="new-password" :required="!config.local_token_configured" :placeholder="config.local_token_configured ? 'Token cadastrado' : 'Token da Alterdata'"></label>
          </template>
          <label v-if="!config.global_mode">Agendamento<select v-model.number="interval"><option v-for="(label,value) in intervals" :key="value" :value="Number(value)">{{ label }}</option></select></label>
        </div>
        <fieldset class="plain-fieldset"><legend>Estabelecimentos autorizados</legend>
          <label v-for="cnpj in config.establishments" :key="cnpj" class="inline-choice"><input type="checkbox" v-model="selected" :value="cnpj">{{ taxId(cnpj) }}</label>
        </fieldset>
        <label class="inline-choice"><input type="checkbox" v-model="enabled">Habilitar sincronização desta empresa</label>
      </form>
      <template #footer><button class="button" @click="closeDialog">Cancelar</button><button type="submit" class="button primary" form="nfstock-company-form" :disabled="busy || (enabled && !selected.length)">Salvar vínculo</button></template>
    </BaseModal>
  </div>
</template>

<style scoped>
.nfstock h2 { margin: 0; }
.nfstock-heading,.nfstock-review li,.nfstock-operation { display:flex;align-items:center;gap:12px;flex-wrap:wrap; }
.nfstock-heading,.nfstock-review li { justify-content:space-between; }
.nfstock-summary { display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:16px;margin:20px 0; }
.nfstock-summary dt,.nfstock-operation small,.nfstock-review small { color:var(--muted);font-size:12px; }
.nfstock-summary dd,.nfstock-operation strong,.nfstock-review small { display:block;margin:4px 0; }
.nfstock-summary dd { font-weight:600; }
.nfstock-operation { border-top:1px solid var(--line);padding-top:14px;align-items:end; }
.nfstock-operation .actions { margin-inline-start:auto;flex-wrap:wrap; }
.nfstock .hint { margin-top:12px; }
.nfstock-review { padding:0;list-style:none; }
.nfstock-review li { padding:10px 0;border-bottom:1px solid var(--line); }
.range-status { display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;border-block-start:1px solid var(--line);margin-top:16px;padding-top:14px; }
.range-status p { margin:4px 0; }
.nfstock-form { display:grid;gap:12px; }
</style>
