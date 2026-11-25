<script setup>
import { computed, onMounted, ref } from 'vue';
import Icon from '../components/Icon.vue';
import BaseModal from '../components/BaseModal.vue';
import { api, ask, notify, state } from '../lib/workspace';
import MinioManagerView from './MinioManagerView.vue';

const admin = computed(() => state.session?.user?.role === 'admin');
const tab = ref('overview'), overview = ref(null), users = ref([]), policies = ref([]);
const error = ref(''), busy = ref(false), selection = ref(null), detail = ref(null);
const commands = {enable:'Habilitar',disable:'Desabilitar',attach:'Vincular',detach:'Desvincular'};
const tabs = [['overview','Visão geral'],['users','Identidades'],['policies','Políticas'],['objects','Buckets e objetos']];
const number = new Intl.NumberFormat('pt-BR');
const metric = value => value == null ? '–' : number.format(value);
function size(value) {
  if (value == null) return '–';
  const unit = value >= 1024 ** 3 ? 'GiB' : value >= 1024 ** 2 ? 'MiB' : value >= 1024 ? 'KiB' : 'B';
  const scale = {GiB:1024 ** 3, MiB:1024 ** 2, KiB:1024, B:1};
  return new Intl.NumberFormat('pt-BR',{maximumFractionDigits:1}).format(value / scale[unit]) + ' ' + unit;
}
async function run(callback) {
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  try { await callback(); }
  catch (fault) { error.value = fault.message; }
  finally { busy.value = false; }
}
const get = (path, options) => api('/minio-admin/' + path, options);
async function refresh() {
  if (tab.value === 'objects') return;
  await run(async () => {
    if (tab.value === 'overview') overview.value = await get('overview');
    if (tab.value === 'users') users.value = (await get('users')).users;
    if (tab.value === 'policies') policies.value = (await get('policies')).policies;
  });
}
function switchTab(value) {
  if (busy.value) return;
  tab.value = value;
  error.value = '';
  refresh();
}
async function inspect(name) {
  await run(async () => {
    const result = await get('policy?' + new URLSearchParams({policy:name}));
    let value = result.details;
    if (typeof value === 'string') {
      try { value = JSON.parse(value); } catch { /* The client may return the policy as text. */ }
    }
    detail.value = {name, value:typeof value === 'string' ? value : JSON.stringify(value,null,2)};
  });
}
async function prepareLink(user) {
  await run(async () => {
    policies.value = (await get('policies')).policies;
    selection.value = {user, policy:'', action:'attach'};
  });
}
async function change(user, action, policy = null) {
  const message = policy ? `${commands[action]} a política “${policy}” à identidade “${user}”?`
                         : `${commands[action]} a identidade “${user}”?`;
  if (!await ask({title:message, confirmLabel:commands[action],danger:action==='disable' || action==='detach'})) return;
  await run(async () => {
    await get('users',{method:'POST',body:{user,action,policy}});
    selection.value = null;
    users.value = (await get('users')).users;
    notify('Identidade atualizada.');
  });
}
onMounted(() => { if (admin.value) refresh(); });
</script>

<template>
  <MinioManagerView v-if="!admin" />
  <div v-else class="view storage-admin">
    <header class="view-heading">
      <div><h1>Administração MinIO</h1><p>Armazenamento de objetos do Escritura</p></div>
      <button v-if="tab !== 'objects'" class="button" :disabled="busy" type="button" @click="refresh"><Icon name="refresh"/> Atualizar</button>
    </header>
    <nav class="admin-nav" aria-label="Administração MinIO">
      <button v-for="[id,label] in tabs" :key="id" type="button" :class="{active:tab===id}"
        :aria-current="tab===id?'page':undefined" :disabled="busy" @click="switchTab(id)">{{label}}</button>
    </nav>
    <p v-if="error && !selection" class="message error" role="alert">{{error}}</p>
    <p v-if="busy" class="muted" role="status">Consultando o MinIO…</p>
    <MinioManagerView v-if="tab==='objects'" />
    <template v-if="tab==='overview' && overview">
      <p v-if="overview.limited" class="message warning">Visão com a credencial S3. Para métricas completas, use uma credencial com permissão administrativa.</p>
      <dl class="admin-metrics">
        <div class="panel"><dt>{{overview.limited?'Endpoints':'Servidores'}}</dt><dd>{{metric(overview.servers.length)}}</dd></div>
        <div class="panel"><dt>Buckets</dt><dd>{{metric(overview.buckets)}}</dd></div>
        <div class="panel"><dt>Objetos</dt><dd>{{metric(overview.objects)}}</dd></div>
        <div class="panel"><dt>Espaço usado</dt><dd>{{size(overview.usage)}}</dd></div>
      </dl>
      <section class="panel">
        <div class="panel-body"><h2>Servidores</h2><p v-if="overview.region">Região {{overview.region}}</p></div>
        <div class="table-scroll"><table>
          <thead><tr><th>Servidor</th><th>Estado</th><th>Versão</th></tr></thead>
          <tbody><tr v-for="server in overview.servers" :key="server.endpoint">
            <td>{{server.endpoint}}</td><td>{{server.state === 'online' ? 'Online' : server.state || '–'}}</td><td>{{server.version || '–'}}</td>
          </tr></tbody>
        </table></div>
      </section>
    </template>
    <section v-if="tab==='users' && !busy && !error" class="panel">
      <p v-if="!users.length" class="panel-body">Nenhuma identidade adicional cadastrada no MinIO.</p>
      <div v-else class="table-scroll"><table>
        <thead><tr><th>Identidade</th><th>Estado</th><th>Políticas</th><th>Ações</th></tr></thead>
        <tbody><tr v-for="user in users" :key="user.name">
          <td>{{user.name}}</td><td>{{user.status==='enabled'?'Habilitada':user.status==='disabled'?'Desabilitada':user.status}}</td><td>{{user.policies || '–'}}</td>
          <td><div v-if="!user.protected" class="admin-actions">
            <button class="button small" type="button" @click="prepareLink(user.name)">Políticas</button>
            <button v-if="['enabled','disabled'].includes(user.status)" class="button small" type="button"
              @click="change(user.name,user.status==='enabled'?'disable':'enable')">{{user.status==='enabled'?'Desabilitar':'Habilitar'}}</button>
          </div><span v-else>Credencial operacional</span></td>
        </tr></tbody>
      </table></div>
    </section>
    <section v-if="tab==='policies' && !error" class="panel">
      <div v-if="policies.length" class="table-scroll"><table>
        <thead><tr><th>Política</th><th>Ação</th></tr></thead>
        <tbody><tr v-for="name in policies" :key="name"><td>{{name}}</td>
          <td><button class="button small" type="button" :disabled="busy" @click="inspect(name)">Ver regras</button></td>
        </tr></tbody>
      </table></div>
      <p v-else-if="!busy" class="panel-body">Nenhuma política retornada.</p>
    </section>
    <BaseModal v-if="detail" :title="detail.name" @close="detail=null">
      <pre class="policy-text">{{detail.value}}</pre>
      <template #footer><button class="button" @click="detail=null">Fechar</button></template>
    </BaseModal>
    <BaseModal v-if="selection" :title="'Políticas de ' + selection.user" @close="selection=null">
      <p v-if="error" class="message error" role="alert">{{error}}</p>
      <label>Operação<select v-model="selection.action"><option value="attach">Vincular</option><option value="detach">Desvincular</option></select></label>
      <label>Política<select v-model="selection.policy"><option value="">Selecione</option>
        <option v-for="name in policies" :key="name" :value="name">{{name}}</option>
      </select></label>
      <template #footer><button class="button" @click="selection=null">Cancelar</button>
        <button class="button primary" :disabled="busy || !selection.policy"
          @click="change(selection.user,selection.action,selection.policy)">Aplicar</button></template>
    </BaseModal>
  </div>
</template>

<style scoped>
.admin-nav{display:flex;flex-wrap:wrap;gap:.4rem;border-bottom:1px solid var(--line,#dee6ea);margin-bottom:1rem}
.admin-nav button{border:0;border-bottom:2px solid transparent;background:none;color:inherit;padding:.65rem .9rem;cursor:pointer}
.admin-nav button.active{color:#16485b;border-bottom-color:#16485b;font-weight:650}
.admin-nav button:disabled{cursor:wait}
.admin-metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(10rem,1fr));gap:.75rem;margin:0 0 1rem}
.admin-metrics .panel{padding:1rem}
.admin-metrics dd{font-size:1.55rem;font-weight:700;margin:.35rem 0 0}
.admin-metrics dt{color:var(--muted,#536779)}
.admin-actions{display:flex;flex-wrap:wrap;gap:.35rem}
.policy-text{max-height:60vh;overflow:auto}
.storage-admin :deep(.view){padding:0}
.storage-admin :deep(.view > .view-heading){margin-top:0}
</style>
