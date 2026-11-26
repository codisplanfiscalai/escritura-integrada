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
const tabs = [
  ['overview', 'Visão geral', 'dashboard'],
  ['objects', 'Buckets e objetos', 'folder'],
  ['users', 'Identidades', 'user'],
  ['policies', 'Políticas', 'shield'],
];
const search = ref(''), updated = ref(null);
const matches = value => String(value ?? '').toLocaleLowerCase('pt-BR').includes(search.value.trim().toLocaleLowerCase('pt-BR'));
const visibleUsers = computed(() => users.value.filter(user => matches(user.name) || matches(user.policies)));
const visiblePolicies = computed(() => policies.value.filter(matches));
const healthyServers = computed(() => overview.value?.servers.filter(server => server.state === 'online').length ?? 0);
const localTime = new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit' });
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
    if (tab.value === 'overview') {
      overview.value = await get('overview');
      updated.value = new Date();
    }
    if (tab.value === 'users') users.value = (await get('users')).users;
    if (tab.value === 'policies') policies.value = (await get('policies')).policies;
  });
}
function switchTab(value) {
  if (busy.value || tab.value === value) return;
  tab.value = value;
  search.value = '';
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
      <div>
        <h1>Administração MinIO</h1>
        <p>Armazenamento de objetos do Escritura</p>
      </div>
      <div v-if="tab !== 'objects'" class="actions storage-heading-actions">
        <small v-if="tab === 'overview' && updated">Atualizado às {{localTime.format(updated)}}</small>
        <button class="button" :disabled="busy" type="button" @click="refresh">
          <Icon :name="busy ? 'loading' : 'refresh'" :size="15"/> Atualizar
        </button>
      </div>
    </header>
    <nav class="segmented storage-tabs" aria-label="Administração MinIO">
      <button v-for="[id,label,icon] in tabs" :key="id" type="button" :class="{selected:tab===id}"
        :aria-pressed="tab===id" :disabled="busy" @click="switchTab(id)">
        <Icon :name="icon" :size="15"/> {{label}}
      </button>
    </nav>
    <p v-if="error && !selection" class="message error" role="alert">{{error}}</p>
    <p v-if="busy" class="visually-hidden" role="status">Consultando o MinIO…</p>
    <MinioManagerView v-if="tab==='objects'" embedded />
    <template v-else-if="tab==='overview'">
      <div v-if="!overview && busy" class="panel loading-line"><Icon name="loading"/> Consultando o MinIO…</div>
      <template v-if="overview">
        <p v-if="overview.limited" class="message warning storage-limit">
          <Icon name="info" :size="16"/> A credencial S3 permite listar buckets. Métricas de objetos e espaço podem estar indisponíveis.
        </p>
        <dl class="admin-metrics">
          <div class="panel">
            <dt><Icon name="layers" :size="17"/> {{overview.limited ? 'Endpoints' : 'Servidores'}}</dt>
            <dd>{{metric(overview.servers.length)}}</dd>
            <small v-if="overview.servers.length">{{healthyServers}} online</small>
          </div>
          <div class="panel">
            <dt><Icon name="folder" :size="17"/> Buckets</dt>
            <dd>{{metric(overview.buckets)}}</dd>
          </div>
          <div class="panel">
            <dt><Icon name="documents" :size="17"/> Objetos</dt>
            <dd>{{metric(overview.objects)}}</dd>
          </div>
          <div class="panel">
            <dt><Icon name="dashboard" :size="17"/> Espaço usado</dt>
            <dd>{{size(overview.usage)}}</dd>
          </div>
        </dl>
        <div class="storage-overview">
          <section class="panel">
            <div class="panel-heading">
              <div><h2>Servidores</h2><p v-if="overview.region">Região {{overview.region}}</p></div>
              <span v-if="overview.servers.length" class="badge" :class="healthyServers === overview.servers.length ? 'success' : 'warning'">
                <span class="dot" :class="healthyServers === overview.servers.length ? 'green' : 'amber'"></span>
                {{healthyServers === overview.servers.length ? 'Operacional' : 'Verificar conexão'}}
              </span>
            </div>
            <div v-if="overview.servers.length" class="table-scroll" tabindex="0" role="region" aria-label="Servidores MinIO">
              <table>
                <thead><tr><th scope="col">Servidor</th><th scope="col">Estado</th><th scope="col">Versão</th></tr></thead>
                <tbody><tr v-for="server in overview.servers" :key="server.endpoint">
                  <td class="mono">{{server.endpoint}}</td>
                  <td><span class="badge" :class="server.state === 'online' ? 'success' : 'neutral'">
                    {{server.state === 'online' ? 'Online' : server.state || 'Sem estado informado'}}
                  </span></td>
                  <td class="mono nowrap">{{server.version || '—'}}</td>
                </tr></tbody>
              </table>
            </div>
            <p v-else class="storage-empty">Nenhum servidor retornado.</p>
          </section>
          <section class="panel storage-shortcuts">
            <div class="panel-heading"><h2>Gerenciar armazenamento</h2></div>
            <button v-for="[id,label,icon] in tabs.slice(1)" :key="id" class="storage-shortcut" type="button"
              :disabled="busy" @click="switchTab(id)">
              <Icon :name="icon" :size="17"/> {{label}} <Icon name="right" :size="14"/>
            </button>
          </section>
        </div>
      </template>
    </template>
    <section v-else class="panel storage-directory" :aria-busy="busy">
      <div class="panel-heading">
        <div>
          <h2>{{tab === 'users' ? 'Identidades' : 'Políticas de acesso'}}</h2>
          <p v-if="!error">{{tab === 'users' ? visibleUsers.length + ' de ' + users.length : visiblePolicies.length + ' de ' + policies.length}}</p>
        </div>
        <label class="search-field">
          <Icon name="search" :size="15"/>
          <input v-model="search" type="search" :aria-label="tab === 'users' ? 'Buscar identidade' : 'Buscar política'"
            :placeholder="tab === 'users' ? 'Buscar identidade ou política' : 'Buscar política'">
        </label>
      </div>
      <div v-if="tab === 'users' && visibleUsers.length" class="table-scroll" tabindex="0" role="region" aria-label="Identidades no MinIO">
        <table>
          <thead><tr><th scope="col">Identidade</th><th scope="col">Estado</th><th scope="col">Políticas</th><th scope="col">Ações</th></tr></thead>
          <tbody><tr v-for="user in visibleUsers" :key="user.name">
            <td><strong>{{user.name}}</strong></td>
            <td><span class="badge" :class="user.status === 'enabled' ? 'success' : 'neutral'">
              {{user.status === 'enabled' ? 'Habilitada' : user.status === 'disabled' ? 'Desabilitada' : user.status || '—'}}
            </span></td>
            <td>{{user.policies || '—'}}</td>
            <td><div v-if="!user.protected" class="admin-actions">
              <button class="button small" type="button" :disabled="busy" @click="prepareLink(user.name)">Políticas</button>
              <button v-if="['enabled','disabled'].includes(user.status)" class="button small" type="button"
                :disabled="busy" @click="change(user.name,user.status === 'enabled' ? 'disable' : 'enable')">
                {{user.status === 'enabled' ? 'Desabilitar' : 'Habilitar'}}
              </button>
            </div><span v-else class="badge info"><Icon name="lock" :size="12"/> Credencial operacional</span></td>
          </tr></tbody>
        </table>
      </div>
      <div v-else-if="tab === 'policies' && visiblePolicies.length" class="table-scroll" tabindex="0" role="region" aria-label="Políticas no MinIO">
        <table>
          <thead><tr><th scope="col">Política</th><th scope="col">Ação</th></tr></thead>
          <tbody><tr v-for="name in visiblePolicies" :key="name">
            <td><strong>{{name}}</strong></td>
            <td><button class="button small" type="button" :disabled="busy" @click="inspect(name)">
              <Icon name="file" :size="14"/> Ver regras
            </button></td>
          </tr></tbody>
        </table>
      </div>
      <p v-else-if="!error" class="storage-empty" role="status">
        {{busy ? 'Consultando o MinIO…' : search ? 'Nenhum resultado para a busca.' : tab === 'users' ? 'Nenhuma identidade adicional cadastrada.' : 'Nenhuma política retornada.'}}
      </p>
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
.storage-admin .view-heading { margin-bottom: 16px; }
.storage-heading-actions { flex-wrap: wrap; }
.storage-heading-actions small { color: var(--muted); }
.storage-tabs { margin-bottom: 12px; }
.storage-limit { margin: 0 0 12px; }
.admin-metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin: 0 0 12px;
}
.admin-metrics .panel { padding: 13px 14px; }
.admin-metrics dt { display: flex; align-items: center; gap: 8px; color: var(--muted); font-size: 12px; }
.admin-metrics dt svg { color: var(--primary); }
.admin-metrics dd { font-size: 22px; font-weight: 650; margin: 6px 0 0; color: var(--primary); font-variant-numeric: tabular-nums; }
.admin-metrics small { display: block; color: var(--green); margin-top: 2px; }
.storage-overview { display: grid; grid-template-columns: minmax(0, 1fr) minmax(210px, 280px); align-items: start; gap: 12px; }
.storage-admin .panel-heading { padding: 12px 14px; gap: 10px; flex-wrap: wrap; }
.storage-admin h2 { font-size: 14px; }
.storage-shortcuts { padding-bottom: 5px; }
.storage-shortcut {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  border: 0;
  border-top: 1px solid var(--line);
  background: transparent;
  text-align: left;
  color: var(--primary);
  padding: 10px 14px;
  font-size: 12px;
}
.storage-shortcut:hover:not(:disabled) { background: #f3f7f9; }
.storage-shortcut:focus-visible { outline-offset: -3px; }
.storage-shortcut svg:last-child { margin-left: auto; }
.storage-admin th, .storage-admin td { padding: 8px 14px; }
.storage-directory .search-field { max-width: 260px; flex-direction: row; }
.storage-directory td { overflow-wrap: anywhere; }
.storage-empty { padding: 18px 14px; color: var(--muted); font-size: 12px; }
.admin-actions { display: flex; flex-wrap: wrap; gap: 5px; }
.policy-text { max-height: 60vh; overflow: auto; }
.visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
@media (max-width: 880px) {
  .storage-overview { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 610px) {
  .admin-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .storage-admin .view-heading { flex-wrap: wrap; gap: 10px; }
}
</style>
