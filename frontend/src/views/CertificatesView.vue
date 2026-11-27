<script setup>
import { computed, ref } from 'vue';
import BaseModal from '../components/BaseModal.vue';
import CertificateDownload from '../components/CertificateDownload.vue';
import Icon from '../components/Icon.vue';
import { api, notify, state, useResource } from '../lib/workspace';
import { dateTime, normalized, taxId } from '../lib/format';
import { certificateStates, needsCertificateAttention } from '../lib/certificates';
import { services } from '../lib/reception';
const {data,loading,error,reload} = useResource(() => api('/certificates'),{items:[]});
const filter = ref(''), query = ref(''), download = ref(null), editing = ref(null);
const file = ref(null), password = ref(''), environments = ref({}), procuration = ref(false), busy = ref(false), formError = ref('');
const records = computed(() => [...data.value.items].sort((a,b) => {
  const rank = row => row.status==='expired' ? 0 : needsCertificateAttention(row) ? 1 : row.configured ? 2 : 3;
  return rank(a)-rank(b) || (a.days_left ?? Infinity)-(b.days_left ?? Infinity) || a.code.localeCompare(b.code);
}));
const shown = computed(() => records.value.filter(row => (!filter.value || filter.value===row.status ||
  filter.value==='attention' && needsCertificateAttention(row)) &&
  normalized(row.name+' '+row.tax_id+' '+row.code).includes(normalized(query.value))));
const attention = computed(() => records.value.filter(needsCertificateAttention).length);
const installed = computed(() => records.value.filter(row=>row.configured).length);

function edit(row) {
  editing.value = row; file.value = null; password.value = ''; formError.value = '';
  environments.value = Object.fromEntries(Object.keys(services).map(provider=>[provider,[...(row.environments[provider]||[])]]));
  procuration.value = row.allow_adn_procuration;
}
function close() {
  if (busy.value) return;
  editing.value = null; file.value = null; password.value = ''; formError.value = '';
}
async function save() {
  if (busy.value || !file.value || !editing.value) return;
  const row = editing.value;
  const enabled = Object.fromEntries(Object.entries(environments.value).filter(([,values])=>values.length));
  if (!Object.keys(enabled).length) {formError.value = 'Selecione pelo menos um serviço e ambiente.';return;}
  const form = new FormData();
  form.append('certificate',file.value);
  form.append('password',password.value);
  form.append('options',JSON.stringify({version:row.version,environments:enabled,allow_adn_procuration:procuration.value}));
  busy.value = true; formError.value = '';
  try {
    await api('/companies/'+row.id+'/reception-credential',{method:'POST',body:form});
    state.certificateRefresh++;
    notify(row.configured ? 'A1 substituído para '+row.name+'.' : 'A1 instalado para '+row.name+'.');
    editing.value = null; file.value = null;
    await reload();
  } catch(e) { formError.value = e.message; }
  finally { form.delete('certificate'); form.delete('password'); password.value = ''; busy.value = false; }
}
</script>

<template>
  <div class="view cert-manager">
    <header class="view-heading"><div><h1>Certificados digitais</h1>
      <p>Validade, avisos e substituição dos A1 das empresas.</p></div>
      <button class="button" :disabled="loading" @click="reload"><Icon name="refresh"/> Atualizar</button>
    </header>
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <section class="panel cert-panel">
      <div class="cert-controls">
        <label>Empresa<input v-model="query" type="search" placeholder="Razão social, código ou CNPJ"></label>
        <label>Situação<select v-model="filter"><option value="">Todas</option><option value="attention">Precisam de atenção</option>
          <option v-for="(name,key) in certificateStates" :key="key" :value="key">{{ name }}</option>
        </select></label>
        <span>{{ installed }} A1 instalado(s) · {{ attention }} alerta(s)</span>
      </div>
      <div class="table-scroll">
        <table>
          <thead><tr><th>Empresa</th><th>Titular do A1</th><th>Validade</th><th>Situação</th><th>Última substituição</th><th>Ações</th></tr></thead>
          <tbody>
            <tr v-for="row in shown" :key="row.id">
              <td><strong>{{ row.code }} · {{ row.name }}</strong><small>{{ taxId(row.tax_id) }}</small></td>
              <td>{{ row.holder_cnpj ? taxId(row.holder_cnpj) : '—' }}</td>
              <td>{{ row.certificate ? dateTime(row.certificate.valid_until) : '—' }}</td>
              <td><strong :class="{'cert-alert':needsCertificateAttention(row)}">{{ certificateStates[row.status] }}</strong>
                <small v-if="row.status==='expiring'">{{ row.days_left }} dia(s) restantes</small></td>
              <td>{{ row.replaced_at ? dateTime(row.replaced_at) : '—' }}</td>
              <td><div class="cert-actions">
                <button class="button small" @click="edit(row)">{{ row.configured ? 'Substituir' : 'Instalar' }}</button>
                <button v-if="row.configured && !state.session?.demo" class="button small" @click="download=row">Baixar A1</button>
              </div></td>
            </tr>
            <tr v-if="!shown.length"><td colspan="6">{{ loading ? 'Consultando certificados…' : 'Nenhum certificado para estes filtros.' }}</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <CertificateDownload v-if="download" :certificate="download" @close="download=null"/>
    <BaseModal v-if="editing" :title="editing.configured ? 'Substituir certificado A1' : 'Instalar certificado A1'" :subtitle="editing.name" @close="close">
      <form id="certificate-install" @submit.prevent="save">
        <div class="form-grid">
          <label>Arquivo PFX ou P12<input type="file" accept=".pfx,.p12" required :disabled="busy" @change="file=$event.target.files[0]||null"></label>
          <label>Senha do arquivo A1<input v-model="password" type="password" autocomplete="off" maxlength="4096" :disabled="busy"></label>
        </div>
        <fieldset class="cert-settings" :disabled="busy"><legend>Ambientes autorizados</legend>
          <div v-for="(item,provider) in services" :key="provider">
            <strong>{{ item.label }}</strong><label v-for="(name,env) in item.environments" :key="env">
              <input type="checkbox" v-model="environments[provider]" :value="env"> {{ name }}
            </label>
          </div>
          <label><input type="checkbox" v-model="procuration"> Usar no ADN mediante procuração</label>
        </fieldset>
        <p v-if="formError" class="message error" role="alert">{{ formError }}</p>
      </form>
      <template #footer>
        <button class="button" :disabled="busy" @click="close">Cancelar</button>
        <button class="button primary" type="submit" form="certificate-install" :disabled="busy">Salvar certificado</button>
      </template>
    </BaseModal>
  </div>
</template>

<style scoped>
.cert-controls,.cert-actions{display:flex;gap:10px;align-items:end;flex-wrap:wrap}
.cert-controls{padding:14px}
.cert-controls>span{padding:8px 0;color:var(--muted)}
.cert-panel td small{display:block;color:var(--muted);margin-top:4px}
.cert-alert{color:#87550c}
.cert-settings{display:grid;gap:12px;padding:12px;margin-top:14px;border:1px solid var(--line)}
.cert-settings label{display:flex;align-items:center;gap:7px;margin:5px 0}
.cert-settings input[type=checkbox]{width:auto}
</style>
