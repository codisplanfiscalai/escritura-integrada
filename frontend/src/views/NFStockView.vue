<script setup>
import {computed, onActivated, onDeactivated, ref, watch} from 'vue';
import {api, can, company, scope, state} from '../lib/workspace';
import {dateTime,taxId} from '../lib/format';

const config=ref(null), target=ref(''), token=ref(''), message=ref(''), error=ref(''), busy=ref(false);
const crm=ref(''), interval=ref(0), selected=ref([]);
const manage=computed(()=>can('system.integrations','create'));
const runAllowed=computed(()=>manage.value && can('fiscal.imports','import'));
let sequence=0, active=false;

function display(data) {
  config.value=data;
  crm.value=data.crm;
  interval.value=data.interval_minutes;
  selected.value=[...data.targets];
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
onActivated(()=>{if(!active){active=true;reset();}});
onDeactivated(()=>{active=false;reset();});
watch(()=>[state.companyId,state.session?.user?.id],reset);
const labels={completed:'Concluída',partial:'Parcial',failed:'Falhou'};
</script>

<template>
  <div class="view">
    <header class="view-heading">
      <div><h1>NF-Stock</h1><p v-if="company">{{ company.code }} · {{ company.name }}</p></div>
      <button class="button" :disabled="busy || !config" @click="request('')">Atualizar</button>
    </header>
    <p v-if="!state.companyId" class="message warning">Selecione uma empresa com F8.</p>
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <p v-if="message" class="message info" role="status">{{ message }}</p>
    <template v-if="config">
      <section class="panel nfstock-panel">
        <h2>Conexão com a Alterdata</h2>
        <form @submit.prevent="request('settings',{crm,token,targets:selected,interval_minutes:interval})">
          <div class="form-grid">
            <label>Código CRM <input v-model.trim="crm" inputmode="numeric" maxlength="6" pattern="[0-9]{1,6}" required :disabled="busy || !manage"></label>
            <label>Token do NF-Stock <input type="password" v-model="token" autocomplete="new-password" :placeholder="config.token_configured ? '•••••••• · Token protegido' : 'Token do MS-Exportação'" :disabled="busy || !manage"></label>
            <label>Sincronização agendada
              <select v-model.number="interval" :disabled="busy || !manage">
                <option :value="0">Somente manual</option><option :value="60">A cada hora</option>
                <option :value="360">A cada 6 horas</option><option :value="1440">A cada 24 horas</option>
              </select>
            </label>
          </div>
          <fieldset class="plain-fieldset"><legend>Estabelecimentos autorizados</legend>
            <label v-for="cnpj in config.establishments" :key="cnpj" class="choice-card">
              <input type="checkbox" v-model="selected" :value="cnpj" :disabled="busy || !manage"> {{ taxId(cnpj) }}
            </label>
          </fieldset>
          <button v-if="manage" class="button primary" type="submit" :disabled="busy || !selected.length">Salvar conexão</button>
        </form>
      </section>
      <section v-if="config.token_configured" class="panel nfstock-panel">
        <h2>Sincronização</h2>
        <label>Estabelecimento
          <select v-model="target" :disabled="busy"><option v-for="cnpj in config.targets" :key="cnpj" :value="cnpj">{{ taxId(cnpj) }}</option></select>
        </label>
        <p v-if="target">Último NSU confirmado <strong>{{ config.states[target]?.cursor_text || '0' }}</strong></p>
        <p>Os XMLs de NF-e, NFC-e e CT-e ficam na recepção de integrações para conferência. Para períodos fora da cobertura incremental, importe uma exportação XML/ZIP.</p>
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
              <td>{{ entry.queued }}</td><td>{{ entry.cursor_after }}</td>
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
