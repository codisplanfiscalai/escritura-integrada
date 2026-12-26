<script setup>
import {computed, ref, watch} from 'vue';
import {api, ask, notify} from '../lib/workspace';
import {taxId} from '../lib/format';
import Icon from './Icon.vue';

const props = defineProps({companyId: {type: Number, required: true}});
const emit = defineEmits(['dirty', 'busy', 'reception']);
const origin = location.origin;
const download = arch => '/api/downloads/monitor/package/windows-'+arch+'?origin=' + encodeURIComponent(origin);
const base = computed(() => '/companies/' + props.companyId + '/integrations/monitor');
const data = ref(null), editor = ref(null), baseline = ref(''), error = ref(''), token = ref(''), busy = ref(false);
const dirty = computed(() => editor.value !== null && JSON.stringify(editor.value) !== baseline.value);
watch(busy, value => emit('busy', value), {flush:'sync'});
watch(dirty, value => emit('dirty', value), {flush:'sync'});
async function reload() {
  const cid = props.companyId;
  const result = await api(base.value);
  if (cid === props.companyId) data.value = result;
}
async function load() {
  const cid = props.companyId;
  busy.value = true; error.value = '';
  try { await reload(); }
  catch (e) { if (cid === props.companyId) error.value = e.message; }
  finally { if (cid === props.companyId) busy.value = false; }
}
watch(() => props.companyId, () => { data.value = null; editor.value = null; token.value = ''; load(); }, {immediate:true});

const locationForEditor = computed(() => {
  const current = editor.value, settings = data.value;
  if (!current || !settings) return null;
  if (current.id) {
    const taxId = settings.installations.find(i=>i.id===current.id)?.tax_id;
    return settings.company.tax_id === taxId ? settings.company : settings.units.find(u=>u.tax_id===taxId);
  }
  return current.unit == null ? settings.company : settings.units.find(u=>u.id===current.unit);
});
function edit(row = null) {
  error.value = ''; token.value = '';
  const policy = row?.policy;
  editor.value = {id:row?.id || '', name:row?.name || '', unit:null, version:row?.version || 0,
    mode:policy?.mode || 'local', services:[...(policy?.services || [])],
    nfce:{enabled:false,engine:'auto',min_interval_seconds:5,max_attempts:5,max_pending_bytes:536870912,...policy?.nfce_ba_svrs},
    science:policy?.science ?? true, suggest:policy?.folders != null, folders:(policy?.folders || row?.folders || []).join('\n')};
  baseline.value = JSON.stringify(editor.value);
}
async function cancel() {
  if (dirty.value && !await ask({title:'Descartar alterações?',message:'As configurações desta instalação ainda não foram salvas.',confirmLabel:'Descartar'})) return;
  editor.value = null; error.value = '';
}
async function submit() {
  const item = editor.value;
  if (!item || busy.value) return;
  const policy = {mode:item.mode, services:item.mode === 'local' ? item.services : [], science:item.science,
    folders:item.suggest ? item.folders.split(/\r?\n/).map(s=>s.trim()).filter(Boolean) : null};
  if (locationForEditor.value?.uf==='29' || data.value.installations.some(m=>m.id===item.id && m.policy?.nfce_ba_svrs)) {
    policy.nfce_ba_svrs={...item.nfce,enabled:item.mode==='local' && locationForEditor.value?.uf==='29' && item.nfce.enabled};
  }
  await write(item.id ? '/' + item.id + '/settings' : '', item.id ? {policy,version:item.version} : {policy,name:item.name,unit:item.unit});
}
async function write(suffix, body) {
  const cid = props.companyId;
  busy.value = true; error.value = ''; token.value = '';
  try {
    const result = await api(base.value + suffix, {method:'POST', body});
    if (cid !== props.companyId) return;
    token.value = result.token || '';
    editor.value = null;
    notify(result.token ? 'Token emitido para esta instalação.' : 'Instalação atualizada.');
    await reload();
  } catch (e) { if (cid === props.companyId) error.value = e.message; }
  finally { if (cid === props.companyId) busy.value = false; }
}
async function credential(row, revoke) {
  if (busy.value || !await ask({title:revoke?'Revogar acesso?':'Renovar token?',
    message:revoke?'O Monitor perderá acesso a este estabelecimento.':'O token atual será substituído. Informe o novo token no computador.',
    confirmLabel:revoke?'Revogar':'Renovar', danger:revoke})) return;
  await write('/' + row.id + (revoke?'/revoke':'/rotate'), {});
}
</script>

<template>
<section aria-label="Monitor Escriture" class="monitor-settings">
  <header class="monitor-heading"><div><h3>Monitor Escriture</h3><p>Vincule o computador ao estabelecimento e configure a coleta de XML.</p></div>
    <a class="button outline" v-for="arch in ['x64','x86']" :key="arch" :href="download(arch)" download><Icon name="download" :size="16"/>Windows {{ arch === 'x64' ? '64' : '32' }} bits</a>
  </header>
  <p v-if="error" class="message error" role="alert">{{ error }} <button v-if="!data" class="button small" @click="load">Tentar novamente</button></p>
  <p v-if="!data && busy" role="status">Carregando instalações…</p>
  <div v-if="token" class="message success"><label>Token da instalação · copie agora<input readonly :value="token" @focus="$event.target.select()"/></label>
    <button type="button" class="button small" @click="token=''">Ocultar token</button></div>
  <template v-if="data">
    <div v-if="!editor" class="monitor-heading"><strong>Instalações por estabelecimento</strong>
      <button v-if="data.manage" class="button primary" :disabled="busy" @click="edit()"><Icon name="plus" :size="15"/>Nova instalação</button></div>
    <div v-if="!editor" class="table-scroll"><table><thead><tr><th>Instalação / CNPJ</th><th>Coleta fiscal</th><th>Último contato</th><th>Token</th><th>Ações</th></tr></thead>
      <tbody><tr v-for="row in data.installations" :key="row.id">
        <td><strong>{{row.name}}</strong><small>{{taxId(row.tax_id)}}</small></td>
        <td>{{row.policy ? (row.policy.mode==='local'?'No computador':'No servidor') : 'Parâmetros do computador'}}
          <small v-if="row.policy?.services.length">{{row.policy.services.join(', ')}}</small></td>
        <td>{{row.last_seen ? new Date(row.last_seen*1000).toLocaleString('pt-BR') : 'Aguardando vínculo'}}</td>
        <td>{{row.revoked ? 'Revogado' : row.expires == null ? 'Até revogação' : (row.expires*1000 <= Date.now() ? 'Expirado' : 'Válido até') + ' ' + new Date(row.expires*1000).toLocaleDateString('pt-BR')}}</td>
        <td><div class="actions"><button class="button small" :disabled="busy" @click="edit(row)">{{data.manage && !row.revoked ? 'Configurar' : 'Consultar'}}</button>
          <button v-if="data.manage && !row.revoked" class="button small" :disabled="busy" @click="credential(row,false)">Renovar token</button>
          <button v-if="data.revoke && !row.revoked" class="button small" :disabled="busy" @click="credential(row,true)">Revogar</button></div></td>
      </tr><tr v-if="!data.installations.length"><td colspan="5">Nenhum computador vinculado a esta empresa.</td></tr></tbody></table></div>
    <form v-if="editor" @submit.prevent="submit">
      <h4>{{editor.id ? editor.name : 'Nova instalação'}}</h4>
      <fieldset :disabled="busy || !data.manage || !!data.installations.find(row=>row.id===editor.id)?.revoked">
        <div v-if="!editor.id" class="form-grid"><label>Nome da instalação<input v-model.trim="editor.name" required maxlength="100" placeholder="Ex. Computador da matriz"/></label>
          <label>Estabelecimento<select v-model="editor.unit"><option :value="null">Matriz desta empresa</option>
            <option v-for="u in data.units" :key="u.id" :value="u.id">{{u.name}} · {{taxId(u.tax_id)}}</option></select></label></div>
        <label>Endereço do Escriture<input :value="origin" readonly/></label>
        <label>Coleta fiscal<select v-model="editor.mode"><option value="local">Neste computador, com o A1 local</option>
          <option value="server">No servidor, com o A1 da empresa</option></select></label>
        <template v-if="editor.mode==='local'">
          <label>Código IBGE da UF<input :value="locationForEditor?.uf ? locationForEditor.state + ' · ' + locationForEditor.uf : 'Preencha a UF no cadastro do estabelecimento'" readonly/></label>
          <template v-if="locationForEditor?.uf==='29'">
            <label class="monitor-switch"><input type="checkbox" v-model="editor.nfce.enabled">NFC-e Bahia · obter XML por chave</label>
            <div v-if="editor.nfce.enabled" class="form-grid"><label>Motor<select v-model="editor.nfce.engine"><option value="auto">Automático</option><option v-if="editor.nfce.engine==='http'" value="http" disabled>HTTP indisponível · selecione Automático</option><option value="browser">Navegador da estação</option></select></label>
              <label>Intervalo mínimo (s)<input v-model.number="editor.nfce.min_interval_seconds" type="number" min="5" max="3600" required></label>
              <label>Tentativas<input v-model.number="editor.nfce.max_attempts" type="number" min="1" max="10" required></label>
              <label>Limite de XMLs pendentes (MiB)<input type="number" min="8" max="512" step="any" :value="editor.nfce.max_pending_bytes/1048576" @input="editor.nfce.max_pending_bytes=Math.round(Number($event.target.value)*1048576)" required></label></div>
          </template>
          <div class="section-label">Serviços consultados no computador</div><div class="monitor-choices"><label v-for="s in data.services" :key="s">
            <input v-model="editor.services" type="checkbox" :value="s"/>{{s==='NFS-e'?'NFS-e nacional':s}}</label></div>
          <label class="monitor-check"><input v-model="editor.science" type="checkbox"/>Registrar Ciência da Emissão ao receber resumo elegível de NF-e</label>
        </template>
        <p v-else>Configure os serviços e o certificado A1 da empresa em <button type="button" class="button small" @click="emit('reception')">Recepção fiscal</button>.</p>
        <div class="section-label">Pastas de captura</div>
        <label class="monitor-check"><input v-model="editor.suggest" type="checkbox"/>Indicar as pastas pelo portal</label>
        <label v-if="editor.suggest">Caminhos no computador, um por linha<textarea v-model="editor.folders" rows="3" placeholder="C:\Fiscal\XML"/></label>
        <p>O operador confirma as pastas e seleciona o certificado no Monitor deste computador ao validar o vínculo.</p>
        <div v-if="editor.id"><strong>Pastas informadas pelo computador</strong><p class="paths">{{data.installations.find(row=>row.id===editor.id)?.folders?.join('\n') || 'Nenhuma pasta informada.'}}</p></div>
        <button v-if="data.manage && !data.installations.find(row=>row.id===editor.id)?.revoked" class="button primary" type="submit">{{editor.id?'Salvar configuração':'Criar instalação e emitir token'}}</button>
      </fieldset>
      <button class="button" type="button" :disabled="busy" @click="cancel">Voltar às instalações</button>
    </form>
  </template>
</section>
</template>

<style scoped>
.monitor-settings {display:grid;gap:14px}
.monitor-heading,.monitor-choices,.monitor-check {display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.monitor-heading {justify-content:space-between}
.monitor-settings h3,.monitor-settings h4,.monitor-settings p {margin:0}
.monitor-settings small {display:block;color:var(--muted)}
.monitor-settings fieldset {display:grid;gap:12px;border:0;padding:0;margin:12px 0}
.monitor-settings fieldset>button {justify-self:start}
.monitor-choices label,.monitor-settings .monitor-check {display:inline-flex;align-items:center;gap:7px}
.monitor-settings input[type=checkbox] {width:auto;min-height:0;margin:0}
.monitor-settings .paths {white-space:pre-line;overflow-wrap:anywhere}
</style>
