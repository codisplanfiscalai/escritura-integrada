<script setup>
import {computed, ref, watch} from 'vue';
import {api, scope} from '../lib/workspace';

const props = defineProps({companyId: Number, initialEnv: String});
const emit = defineEmits(['dirty', 'busy']);
const env = ref(props.initialEnv || 'beta-producao'), service = ref('CBS');
const form = ref(null), baseline = ref(''), busy = ref(false), error = ref(''), notice = ref('');
const dirty = computed(() => !!form.value && JSON.stringify(form.value) !== baseline.value);
const endpoint = computed(() => scope('/assisted/' + (service.value === 'CBS' ? 'settings' : 'ibs/settings') + '?env=' + env.value, props.companyId));
let generation = 0;
watch(dirty, value => emit('dirty',value), {flush:'sync'});
watch(busy, value => emit('busy',value), {flush:'sync'});

function setForm(data) {
  const common = {...data, client_id:'', client_secret:''};
  form.value = service.value === 'CBS' ? {...common, consumer:data.consumer || '',
    api_url:data.api_url || (env.value === 'beta-producao' ? 'https://api.receitafederal.gov.br/apuracao-cbs/v2' : ''),
    token_url:data.token_url || 'https://api.receitafederal.gov.br/token', services:data.services || [],
    hosts:(data.download_hosts || []).join(', ')} : {...common, token_contrib:'',
    registration_url:data.registration_url || '', download_template:data.download_template || '',
    webhook_url:data.webhook_url || location.origin + '/integrations/v1/companies/' + props.companyId + '/assisted/ibs/' + env.value};
  baseline.value = JSON.stringify(form.value);
}
async function load() {
  const seq = ++generation;
  busy.value = true; error.value = ''; notice.value = ''; form.value = null;
  try { const data = await api(endpoint.value); if (seq === generation) setForm(data); }
  catch (e) { if (seq === generation) error.value = e.message; }
  finally { if (seq === generation) busy.value = false; }
}
async function save() {
  if (!dirty.value || busy.value) return;
  const seq = generation, {hosts, ...body} = form.value;
  if (service.value === 'CBS') body.download_hosts = hosts.split(',').map(h=>h.trim()).filter(Boolean);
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
  <form v-if="form" @submit.prevent="save">
    <p class="muted">{{form.configured ? 'Credencial cadastrada. Preencha os campos de segredo apenas para substituí-los.' : 'Informe as credenciais fornecidas para este ambiente.'}}</p>
    <fieldset class="form-grid" :disabled="busy">
      <label>Client ID<input v-model.trim="form.client_id" :required="!form.configured" autocomplete="off" :placeholder="form.configured?'Manter atual':''"></label>
      <label>Client secret<input v-model="form.client_secret" type="password" :required="!form.configured" autocomplete="new-password" :placeholder="form.configured?'Manter atual':''"></label>
      <template v-if="service==='CBS'">
        <label>Titular da credencial (CPF/CNPJ)<input required v-model.trim="form.consumer"></label>
        <label>Consultas agendadas<select v-model.number="form.interval"><option :value="0">Somente manual</option><option v-for="n in [8,12,24]" :key="n" :value="n">A cada {{n}} horas</option></select></label>
        <label>URL de autenticação<input required type="url" v-model.trim="form.token_url"></label>
        <label>URL da API<input required type="url" v-model.trim="form.api_url"></label>
        <label class="span-2">Hosts de download autorizados (separados por vírgula)<input required v-model="form.hosts"></label>
        <label><input type="checkbox" value="pagamento" v-model="form.services"> Pagamentos habilitados</label>
        <label><input type="checkbox" value="recolhimento" v-model="form.services"> Recolhimentos habilitados</label>
      </template>
      <template v-else>
        <label>Token do webhook<input type="password" v-model="form.token_contrib" :required="!form.configured" autocomplete="new-password" :placeholder="form.configured?'Manter atual':''"></label>
        <label>URL de habilitação<input required type="url" v-model.trim="form.registration_url"></label>
        <label>URL de download com {idArq}<input required type="url" v-model.trim="form.download_template"></label>
        <label>URL pública do webhook<input required type="url" v-model.trim="form.webhook_url"></label>
      </template>
    </fieldset>
    <div class="actions"><button type="button" class="button" :disabled="!dirty || busy" @click="load">Descartar</button><button class="button primary" :disabled="!dirty || busy">Salvar parâmetros {{service}}</button></div>
    <p v-if="notice" role="status" class="message success">{{notice}}</p>
  </form>
</template>
