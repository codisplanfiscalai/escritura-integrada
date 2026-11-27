<script setup>
import {computed, onActivated, onDeactivated, ref, watch} from 'vue';
import {api, can, company, scope, state} from '../lib/workspace';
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
    if(save) {globalToken.value=''; await request('');}
  } catch(e) {if(id===globalSequence) globalError.value=e.message;}
  finally {if(id===globalSequence) globalBusy.value=false;}
}
function saveCompany() {
  return request('settings',config.value.global_mode ? {targets:selected.value,enabled:enabled.value}
    : {crm:crm.value,token:token.value,targets:selected.value,interval_minutes:interval.value});
}
const manage=computed(()=>can('system.integrations','create'));
const runAllowed=computed(()=>manage.value && can('fiscal.imports','import'));
let sequence=0, active=false;

function display(data) {
  config.value=data;
  crm.value=data.crm;
  interval.value=data.interval_minutes;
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
    const response=await api(path, action ? {method:'POST',body} : {});
    if(!current()) return;
    if(!action || action==='settings') {
      display(response);
      if(action) { token.value=''; message.value='Configuração salva.'; }
    } else if(action==='check') {
      message.value=`Conexão autorizada. ${response.available} registro(s) informado(s) pelo NF-Stock.`;
    } else {
      const updated=await api(scope('/integrations/nfstock',companyId));
      if(!current()) return;
      display(updated);
      if(action==='reprocess') message.value='Protocolo devolvido à fila de conferência.';
      else if(response.state==='completed') message.value=`Sincronização concluída. ${response.queued} XML(s) encaminhado(s) para conferência.`;
      else error.value=response.detail;
    }
  } catch(e) { if(current()) error.value=e.message; }
  finally { if(current()) busy.value=false; }
}

function reset() {
  ++sequence;
  config.value=null;target.value='';token.value='';message.value='';error.value='';busy.value=false;
  if(active) request('');
}
onActivated(()=>{if(!active){active=true;reset();requestGlobal();}});
onDeactivated(()=>{active=false;reset();++globalSequence;globalBusy.value=false;globalConfig.value=null;globalToken.value='';});
watch(()=>state.session?.user?.id,()=>{++globalSequence;globalBusy.value=false;globalConfig.value=null;globalToken.value='';requestGlobal();});
watch(()=>[state.companyId,state.session?.user?.id],reset);
const labels={completed:'Concluída',partial:'Parcial',failed:'Falhou'};
</script>

<template>
  <div class="view">
    <header class="view-heading">
      <div><h1>NF-Stock</h1><p v-if="company">{{ company.code }} · {{ company.name }}</p></div>
      <button class="button" :disabled="busy || !config" @click="request('')">Atualizar</button>
    </header>
    <section v-if="admin" class="panel nfstock-panel">
      <h2>Conexão global com a Alterdata</h2>
      <p>Um Código CRM e um token para o escritório. Cada empresa controla quais CNPJs serão consultados.</p>
      <p v-if="globalError" class="message error" role="alert">{{ globalError }} <button type="button" @click="requestGlobal()">Atualizar parâmetros</button></p>
      <form v-if="globalConfig" @submit.prevent="requestGlobal(true)">
        <div class="form-grid">
          <label>Código CRM <input v-model.trim="globalCrm" inputmode="numeric" maxlength="6" pattern="[0-9]{1,6}" required :disabled="globalBusy"></label>
          <label>Token da conta NF-Stock <input v-model="globalToken" type="password" autocomplete="new-password" :disabled="globalBusy" :required="!globalConfig.configured" :placeholder="globalConfig.configured ? '•••••••• · Token protegido' : 'Token da Alterdata'"></label>
          <label>Intervalo global
            <select v-model.number="globalInterval" :disabled="globalBusy">
              <option v-for="(label,value) in intervals" :key="value" :value="Number(value)">{{ label }}</option>
            </select>
          </label>
        </div>
        <fieldset :disabled="globalBusy" class="plain-fieldset">
          <label class="choice-card"><input type="checkbox" v-model="globalEnabled"> Ativar integração global</label>
          <label class="choice-card"><input type="checkbox" v-model="defaultActive"> Pré-marcar habilitação nos vínculos por empresa</label>
        </fieldset>
        <p class="hint">Novos vínculos só sincronizam após salvar os CNPJs. Consulta em leitura, sem enviar documentos ao NF-Stock.</p>
        <button :disabled="globalBusy" type="submit" class="button primary">Salvar parâmetros globais</button>
        <span v-if="globalConfig.configured" class="hint" role="status"> {{ globalConfig.enabled ? 'Conexão global habilitada' : 'Conexão global pausada' }}</span>
      </form>
    </section>
    <p v-if="!state.companyId" class="message warning">Selecione uma empresa com F8 para configurar seus estabelecimentos.</p>
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <p v-if="message" class="message info" role="status">{{ message }}</p>
    <template v-if="config">
      <section class="panel nfstock-panel">
        <h2>{{ config.global_mode ? 'Vínculo da empresa' : 'Conexão legada da empresa' }}</h2>
        <form @submit.prevent="saveCompany">
          <div v-if="!config.global_mode" class="form-grid">
            <label>Código CRM <input v-model.trim="crm" inputmode="numeric" maxlength="6" pattern="[0-9]{1,6}" required :disabled="busy || !manage"></label>
            <label>Token do NF-Stock <input type="password" v-model="token" autocomplete="new-password" :placeholder="config.token_configured ? '•••••••• · Token protegido' : 'Token do MS-Exportação'" :disabled="busy || !manage"></label>
            <label>Sincronização agendada
              <select v-model.number="interval" :disabled="busy || !manage">
                <option :value="0">Somente manual</option><option :value="60">A cada hora</option>
                <option :value="360">A cada 6 horas</option><option :value="1440">A cada 24 horas</option>
              </select>
            </label>
          </div>
          <label v-if="config.global_mode" class="choice-card"><input type="checkbox" v-model="enabled" :disabled="busy || !manage"> Habilitar NF-Stock para esta empresa</label>
          <p v-if="config.global_mode && !config.company_linked" class="hint">Revise os CNPJs e salve o vínculo para começar a sincronizar.</p>
          <p v-if="config.global_mode" class="hint">Intervalo herdado: {{ intervals[config.interval_minutes] }}. {{ config.global_enabled ? '' : 'Conexão global pausada.' }}</p>
          <fieldset class="plain-fieldset"><legend>Estabelecimentos autorizados</legend>
            <label v-for="cnpj in config.establishments" :key="cnpj" class="choice-card">
              <input type="checkbox" v-model="selected" :value="cnpj" :disabled="busy || !manage"> {{ taxId(cnpj) }}
            </label>
          </fieldset>
          <button v-if="manage" class="button primary" type="submit" :disabled="busy || (!selected.length && (!config.global_mode || enabled))">{{ config.global_mode ? 'Salvar vínculo' : 'Salvar conexão' }}</button>
        </form>
      </section>
      <section v-if="config.token_configured && (!config.global_mode || (config.global_enabled && config.company_enabled))" class="panel nfstock-panel">
        <h2>Sincronização</h2>
        <label>Estabelecimento
          <select v-model="target" :disabled="busy"><option v-for="cnpj in config.targets" :key="cnpj" :value="cnpj">{{ taxId(cnpj) }}</option></select>
        </label>
        <p v-if="target">Último NSU confirmado <strong>{{ config.states[target]?.cursor_text || '0' }}</strong></p>
        <p>Os XMLs de NF-e, NFC-e, CT-e e NFS-e Padrão Nacional ficam na recepção de integrações para conferência. Para períodos fora da cobertura incremental, importe uma exportação XML/ZIP.</p>
        <div class="actions" v-if="runAllowed">
          <button class="button" :disabled="busy || !target" @click="request('check',{target})">Testar conexão</button>
          <button class="button primary" :disabled="busy || !target" @click="request('sync',{target})">Sincronizar ou retomar</button>
        </div>
      </section>
      <section v-if="config.review.length" class="panel nfstock-panel">
        <h2>Protocolos para revisar</h2>
        <ul>
          <li v-for="batch in config.review" :key="batch.protocol">
            {{ batch.filename }} · {{ taxId(batch.establishment) }} · {{ dateTime(batch.created) }}
            <button v-if="runAllowed && config.targets.includes(batch.establishment)" class="button small" :disabled="busy"
              @click="request('reprocess',{protocol:batch.protocol})">Reprocessar</button>
          </li>
        </ul>
      </section>
      <section class="panel nfstock-panel">
        <h2>Histórico recente</h2>
        <div class="table-scroll"><table>
          <thead><tr><th>Execução</th><th>Estabelecimento</th><th>Situação</th><th>XMLs na fila</th><th>NSU confirmado</th></tr></thead>
          <tbody>
            <tr v-for="entry in config.history" :key="entry.id">
              <td>{{ dateTime(entry.started_at) }}</td><td>{{ taxId(entry.target) }}</td>
              <td>{{ labels[entry.state] }}<small v-if="entry.detail" class="cell-secondary">{{ entry.detail }}</small></td>
              <td>{{ entry.queued }}</td><td>{{ entry.cursor_after_text || entry.cursor_after }}</td>
            </tr>
            <tr v-if="!config.history.length"><td colspan="5">Nenhuma sincronização registrada.</td></tr>
          </tbody>
        </table></div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.nfstock-panel{padding:16px;margin-block:12px}
.nfstock-panel fieldset{margin-block:12px}
.nfstock-panel .choice-card{display:inline-flex;margin:4px}
</style>
