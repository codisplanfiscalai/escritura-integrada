<script setup>
import {computed, ref, watch} from 'vue';
import Icon from './Icon.vue';
import {api, scope} from '../lib/workspace';

const props = defineProps({companyId: Number, initialEnv: String});
const emit = defineEmits(['dirty', 'busy']);
const env = ref(props.initialEnv || 'beta-producao'), service = ref('CBS');
const form = ref(null), baseline = ref(''), busy = ref(false), error = ref(''), notice = ref('');
const advanced = ref(false), representative = ref(false), canEnable = ref(false), canEdit = ref(false);
const savedConsumer = ref(''), savedInterval = ref(0);
const isCBS = computed(() => service.value === 'CBS');
const hasDefaultHolder = computed(() => /^(?:[0-9]{11}|[0-9]{14})$/.test(savedConsumer.value));
const dirty = computed(() => !!form.value && JSON.stringify(form.value) !== baseline.value);
const endpoint = computed(() => scope('/assisted/' + (service.value === 'CBS' ? 'settings' : 'ibs/settings') + '?env=' + env.value, props.companyId));
let generation = 0;
watch(dirty, value => emit('dirty',value), {flush:'sync'});
watch(busy, value => emit('busy',value), {flush:'sync'});

function setForm(data) {
  if ('can_enable' in data) canEnable.value = data.can_enable;
  if ('can_edit' in data) canEdit.value = data.can_edit;
  savedConsumer.value = data.consumer || '';
  savedInterval.value = data.interval || 0;
  representative.value = isCBS.value && !data.configured && !hasDefaultHolder.value;
  const common = {...data, client_id:'', client_secret:''};
  form.value = service.value === 'CBS' ? {...common, consumer:representative.value ? '' : data.consumer || '',
    services:data.services || [], download_mode:data.download_mode || 'hosts',
    hosts:(data.download_hosts || []).join(', ')} : {...common, token_contrib:'',
    registration_url:data.registration_url || '', download_template:data.download_template || '',
    webhook_url:data.webhook_url || location.origin + '/integrations/v1/companies/' + props.companyId + '/assisted/ibs/' + env.value};
  baseline.value = JSON.stringify(form.value);
}
async function load() {
  const seq = ++generation;
  busy.value = true; error.value = ''; notice.value = ''; form.value = null; advanced.value = false;
  canEnable.value = false; canEdit.value = false;
  try { const data = await api(endpoint.value); if (seq === generation) setForm(data); }
  catch (e) { if (seq === generation) error.value = e.message; }
  finally { if (seq === generation) busy.value = false; }
}
function changeHolder() {
  form.value.consumer = representative.value ? '' : savedConsumer.value;
}
async function enableCBS() {
  if (busy.value || !canEnable.value || savedInterval.value) return;
  const seq = generation;
  const body = {version:form.value.version};
  if (!form.value.configured) Object.assign(body, {client_id:form.value.client_id, client_secret:form.value.client_secret,
    consumer:form.value.consumer});
  busy.value = true; error.value = ''; notice.value = '';
  try {
    const data = await api(scope('/assisted/cbs/enable?env='+env.value,props.companyId), {method:'POST',body});
    if (seq === generation) {
      setForm(data);
      notice.value = 'CBS habilitada. A primeira consulta será processada em segundo plano.';
    }
  } catch (e) { if (seq === generation) error.value = e.message; }
  finally { if (seq === generation) busy.value = false; }
}
async function pauseCBS() {
  if (busy.value || dirty.value) return;
  form.value.interval = 0;
  await save();
  if (!error.value) notice.value = 'Agendamento pausado. A credencial continua cadastrada.';
  else if (form.value) form.value.interval = savedInterval.value;
}
async function save() {
  if (!dirty.value || busy.value) return;
  const seq = generation, {hosts, ...body} = form.value;
  if (isCBS.value) body.download_hosts = body.download_mode === 'receita' ? [] : hosts.split(',').map(h=>h.trim()).filter(Boolean);
  busy.value = true; error.value = ''; notice.value = '';
  try {
    const data = await api(endpoint.value, {method:'PUT',body});
    if (seq === generation) { setForm(data); notice.value = 'Parâmetros salvos para esta empresa e ambiente.'; }
  } catch (e) { if (seq === generation) error.value = e.message; }
  finally { if (seq === generation) busy.value = false; }
}
watch(endpoint,load,{immediate:true});
</script>
<template>
  <h3>Reforma tributária</h3>
  <div class="form-grid">
    <label>Serviço<select v-model="service" :disabled="busy || dirty"><option>CBS</option><option>IBS</option></select></label>
    <label>Ambiente<select v-model="env" :disabled="busy || dirty"><option value="beta-producao">Produção</option><option value="piloto-producao-restrita">Homologação</option></select></label>
  </div>
  <p v-if="busy" role="status">Aguarde…</p><p v-if="error" class="message error" role="alert">{{error}} <button v-if="!form" class="text-button" @click="load">Tentar novamente</button></p>
  <form v-if="form" @submit.prevent="isCBS && !advanced ? enableCBS() : save()">
    <div v-if="isCBS" class="cbs-connection">
      <div><strong>{{ form.configured ? (savedInterval ? 'Consultas automáticas habilitadas' : 'Credencial cadastrada') : 'Conectar à Receita Federal' }}</strong>
        <p v-if="!form.configured" class="muted">Informe a credencial da matriz ou do procurador. Para obtê-la, entre no gov.br e procure “Gerar Credencial de Acesso”. O portal aceita certificado digital vinculado ao CPF.</p>
        <p v-else-if="!advanced" class="muted">{{ form.interval ? 'Débitos e créditos a cada '+form.interval+' horas.' : 'Habilite para consultar débitos e créditos a cada 24 horas.' }}</p>
      </div>
      <a v-if="!form.configured" class="button" href="https://servicos.receitafederal.gov.br/" target="_blank" rel="noopener noreferrer" aria-label="Gerar credencial na Receita (abre em nova guia)">Gerar credencial na Receita <Icon name="external" :size="14"/></a>
    </div>
    <p v-else class="muted">{{form.configured ? 'Credencial cadastrada. Preencha os campos de segredo apenas para substituí-los.' : 'Informe as credenciais fornecidas para este ambiente.'}}</p>
    <fieldset v-if="!isCBS || advanced || !form.configured" class="form-grid reform-fields" :disabled="busy || (isCBS && !canEdit)">
      <label>Client ID<input v-model.trim="form.client_id" :required="!form.configured" autocomplete="off" :placeholder="form.configured?'Manter atual':''"></label>
      <label>Client secret<input v-model="form.client_secret" type="password" :required="!form.configured" autocomplete="new-password" :placeholder="form.configured?'Manter atual':''"></label>
      <template v-if="isCBS && !advanced && !form.configured">
        <label v-if="hasDefaultHolder" class="holder-choice"><input type="checkbox" v-model="representative" @change="changeHolder">Informar outro titular (matriz ou procurador)</label>
        <label v-if="representative">CPF ou CNPJ do titular<input v-model.trim="form.consumer" required maxlength="18"></label>
        <span v-else class="muted">Titular da credencial · {{ form.consumer }}</span>
      </template>
      <template v-if="isCBS && advanced">
        <label>Titular da credencial (CPF/CNPJ)<input required v-model.trim="form.consumer"></label>
        <label>Consultas agendadas<select v-model.number="form.interval"><option :value="0">Somente manual</option><option v-for="n in [8,12,24]" :key="n" :value="n">A cada {{n}} horas</option></select></label>
        <label>URL de autenticação<input required type="url" v-model.trim="form.token_url"></label>
        <label>URL da API<input required type="url" v-model.trim="form.api_url"></label>
        <label>Download dos retornos<select v-model="form.download_mode"><option value="receita">Endereço assinado pela Receita</option><option value="hosts">Restringir a hosts cadastrados</option></select></label>
        <label v-if="form.download_mode==='hosts'">Hosts de download autorizados (separados por vírgula)<input required v-model="form.hosts"></label>
        <label><input type="checkbox" value="pagamento" v-model="form.services"> Pagamentos habilitados</label>
        <label><input type="checkbox" value="recolhimento" v-model="form.services"> Recolhimentos habilitados</label>
      </template>
      <template v-if="!isCBS">
        <label>Token do webhook<input type="password" v-model="form.token_contrib" :required="!form.configured" autocomplete="new-password" :placeholder="form.configured?'Manter atual':''"></label>
        <label>URL de habilitação<input required type="url" v-model.trim="form.registration_url"></label>
        <label>URL de download com {idArq}<input required type="url" v-model.trim="form.download_template"></label>
        <label>URL pública do webhook<input required type="url" v-model.trim="form.webhook_url"></label>
      </template>
    </fieldset>
    <p v-if="isCBS && !advanced && !form.configured" class="muted">Ao habilitar, o Escritura agenda a primeira consulta de débitos e créditos e repete a cada 24 horas.</p>
    <div class="actions">
      <button v-if="isCBS" type="button" class="text-button" :aria-expanded="advanced" :disabled="busy || (advanced && dirty)" @click="advanced=!advanced">{{advanced?'Fechar ajustes':'Ajustes avançados'}}</button>
      <template v-if="isCBS && !advanced">
        <button v-if="dirty" type="button" class="button" :disabled="busy" @click="load">Descartar</button>
        <template v-if="form.configured && savedInterval">
          <button v-if="canEdit" type="button" class="button" :disabled="busy" @click="pauseCBS">Pausar consultas</button>
        </template>
        <button v-else-if="canEnable" class="button primary" :disabled="busy">Habilitar CBS</button>
        <span v-else class="muted">A habilitação exige permissão de editar a empresa e iniciar consultas fiscais.</span>
      </template>
      <template v-else>
        <button type="button" class="button" :disabled="!dirty || busy" @click="load">Descartar</button><button class="button primary" :disabled="!dirty || busy || (isCBS && !canEdit)">Salvar parâmetros {{service}}</button>
      </template>
    </div>
    <p v-if="notice" role="status" class="message success">{{notice}}</p>
  </form>
</template>

<style scoped>
.cbs-connection{display:flex;align-items:center;justify-content:space-between;gap:1rem;flex-wrap:wrap;margin:1rem 0}
.cbs-connection p{margin:.3rem 0 0}
.reform-fields{border:0;margin:0;padding:0;min-width:0}
.reform-fields .holder-choice{display:flex;flex-direction:row;align-items:center;gap:.5rem}
</style>
