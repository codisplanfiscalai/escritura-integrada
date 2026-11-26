<script setup>
import { computed, onActivated, onDeactivated, onMounted, onUnmounted, ref } from 'vue';
import BaseModal from '../components/BaseModal.vue';
import Icon from '../components/Icon.vue';
import { api, ask, notify, saveDownload, state } from '../lib/workspace';

defineProps({ embedded: Boolean });

const availability = ref(null);
const isAdmin = computed(() => !!availability.value?.admin);
const buckets = ref(null), bucket = ref(''), prefix = ref(''), search = ref('');
const folders = ref([]), objects = ref([]), nextCursor = ref(null), pageCursors = ref([null]);
const section = ref('objetos'), settings = ref(null), history = ref([]);
const details = ref(null), versions = ref(null), keyLookup = ref('');
const form = ref(null), busy = ref(false), error = ref('');
const archiveForm = ref(null);
const copyForm = ref(null);
const selection = ref([]), uploads = ref(null);
let generation = 0;

const active = computed(() => buckets.value?.find(item => item.name === bucket.value));
const writable = computed(() => isAdmin.value && !!active.value);
const limitLabel = computed(() => (availability.value?.stream_upload_limit || 0) / 1024 / 1024 + ' MiB');
const selectable = computed(() => objects.value.filter(item => !item.key.endsWith('/')).map(item => item.key));
const allSelected = computed(() => selectable.value.length > 0 && selection.value.length === selectable.value.length);
const formTitle = computed(() => ({bucket:'Criar bucket', folder:'Nova pasta', upload:'Enviar arquivos'})[form.value?.kind]);
const pagination = new Intl.NumberFormat('pt-BR');
const dates = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' });

function date(value) {
  const time = value && new Date(value);
  return time && Number.isFinite(time.getTime()) ? dates.format(time) : '—';
}
function bytes(value) { return value === null || value === undefined ? '—' : pagination.format(value) + ' B'; }
function request(path, values = {}, responseType = undefined) {
  return api('/minio-manager' + path, { method: 'POST', body: values, responseType });
}

async function work(callback) {
  if (busy.value) return;
  const token = generation;
  busy.value = true;
  error.value = '';
  try { await callback(() => token === generation); }
  catch (err) { if (token === generation) error.value = err.message; }
  finally { if (token === generation) busy.value = false; }
}

function disconnect() {
  generation += 1;
  buckets.value = null;
  bucket.value = '';
  prefix.value = '';
  search.value = '';
  folders.value = [];
  objects.value = [];
  nextCursor.value = null;
  pageCursors.value = [null];
  section.value = 'objetos';
  settings.value = null;
  history.value = [];
  form.value = null;
  archiveForm.value = null;
  copyForm.value = null;
  selection.value = [];
  uploads.value = null;
  details.value = null;
  versions.value = null;
  keyLookup.value = '';
  busy.value = false;
  error.value = '';
}
onDeactivated(disconnect);
onUnmounted(disconnect);
function initialize() {
  return work(async current => {
    const data = await api('/minio-manager');
    if (!current()) return;
    availability.value = data;
    if (data.available) await loadBuckets(current);
  });
}
onMounted(initialize);
onActivated(initialize);

async function bindCompany(id) {
  const name = bucket.value;
  await work(async current => {
    await api('/minio-manager/company', {method:'PUT', body:{bucket:name, company_id:id ? Number(id) : null}});
    if (current()) active.value.company_id = id ? Number(id) : null;
  });
}
async function loadBuckets(current, desired = bucket.value) {
  const data = await request('/buckets');
  if (!current()) return;
  buckets.value = data.buckets;
  if (!data.buckets.length) { bucket.value = ''; return; }
  const currentBucket = data.buckets.some(item => item.name === desired) ? desired : data.buckets[0].name;
  await loadObjects(currentBucket, currentBucket === bucket.value ? prefix.value : '', [null], current);
}
async function loadObjects(name, path, cursors, current) {
  const data = await request('/objects', { bucket: name, prefix: path, cursor: cursors.at(-1) });
  if (!current()) return;
  bucket.value = name;
  prefix.value = path;
  search.value = path;
  folders.value = data.folders;
  objects.value = data.objects;
  selection.value = [];
  nextCursor.value = data.next_cursor;
  pageCursors.value = cursors;
  details.value = null;
  versions.value = null;
  settings.value = null;
  keyLookup.value = '';
  section.value = 'objetos';
}
function openFolder(path) { return work(current => loadObjects(bucket.value, path, [null], current)); }
function paginate(next) {
  const cursors = next ? [...pageCursors.value, nextCursor.value] : pageCursors.value.slice(0, -1);
  return work(current => loadObjects(bucket.value, prefix.value, cursors, current));
}
function parent() {
  const path = prefix.value.replace(/\/$/, '');
  return openFolder(path.includes('/') ? path.slice(0, path.lastIndexOf('/') + 1) : '');
}
function openSection(next) {
  if (next === 'objetos' && section.value === 'versoes')
    return work(current => loadObjects(bucket.value, prefix.value, [null], current));
  section.value = next;
  details.value = null;
  if (next === 'versionamento' && active.value) return work(async current => {
    const data = await request('/versioning', { bucket: bucket.value });
    if (current()) settings.value = data;
  });
  if (next === 'historico') return work(async current => {
    const data = await api('/minio-manager/history');
    if (current()) history.value = data.items;
  });
}
function openForm(kind) {
  error.value = '';
  form.value = { kind, value: kind === 'bucket' ? '' : prefix.value, files: [] };
}
function chooseFiles(event) {
  const files = Array.from(event.target.files);
  form.value.files = files;
  form.value.value = prefix.value + (files.length === 1 ? files[0].name : '');
}
async function submitUploads(operation, current) {
  const files = operation.files;
  if (!files.length || files.length > 100 || files.some(file => file.size > availability.value.stream_upload_limit))
    throw new Error('Selecione de 1 a 100 arquivos de até ' + limitLabel.value + ' cada.');
  const folder = operation.value ? operation.value.replace(/\/+$/, '') + '/' : '';
  const failures = [];
  uploads.value = {current: 0, total: files.length};
  try {
    for (const file of files) {
      if (!current()) return;
      const key = files.length === 1 ? operation.value : folder + file.name;
      const query = new URLSearchParams({bucket: bucket.value, key});
      try {
        await api('/minio-manager/upload-stream?' + query, {method: 'POST', body: file,
          headers: {'Content-Type': 'application/octet-stream'}});
      } catch (reason) {
        failures.push(file.name + ' · ' + reason.message);
      }
      if (current()) uploads.value.current += 1;
    }
    if (!current()) return;
    form.value = null;
    await loadObjects(bucket.value, prefix.value, [null], current);
    if (!current()) return;
    notify((files.length - failures.length) + ' arquivo(s) enviado(s).');
    if (failures.length) error.value = failures.join('\n');
  } finally {
    if (current()) uploads.value = null;
  }
}
function submitForm() {
  const operation = form.value;
  if (!operation) return;
  return work(async current => {
    if (operation.kind === 'bucket') {
      const name = operation.value.trim();
      await request('/bucket-action', { bucket: name, action: 'create' });
      if (!current()) return;
      form.value = null;
      notify('Bucket criado.');
      await loadBuckets(current, name);
      return;
    }
    if (operation.kind === 'upload') return submitUploads(operation, current);
    await request('/folder', { bucket: bucket.value, prefix: operation.value });
    if (!current()) return;
    form.value = null;
    notify('Pasta criada.');
    await loadObjects(bucket.value, prefix.value, [null], current);
  });
}
async function removeBucket() {
  const name = bucket.value;
  const confirmation = await ask({
    title: 'Excluir bucket?', message: 'Confirme a remoção do bucket vazio “' + name + '”.',
    inputLabel: 'Digite o nome do bucket', required: true, confirmLabel: 'Excluir bucket', danger: true,
  });
  if (!confirmation) return;
  await work(async current => {
    await request('/bucket-action', { bucket: name, confirmation, action: 'delete' });
    if (!current()) return;
    bucket.value = '';
    notify('Bucket excluído.');
    await loadBuckets(current);
  });
}
function inspect(key) {
  return work(async current => {
    const data = await request('/metadata', { bucket: bucket.value, key });
    if (current()) details.value = { key, ...data };
  });
}
function showVersions(key, cursor = null) {
  return work(current => fetchVersions(key, cursor, current));
}
async function fetchVersions(key, cursor, current) {
  const data = await request('/versions', { bucket: bucket.value, key, cursor });
  if (!current()) return;
  section.value = 'versoes';
  const items = cursor ? [...(versions.value?.items || []), ...data.versions] : data.versions;
  versions.value = { key, items, cursor: data.next_cursor };
}
function download(key, versionId = null) {
  return work(async current => {
    const data = await request('/download', { bucket: bucket.value, key, version_id: versionId }, 'blob');
    if (!current()) return;
    saveDownload(data, key.replace(/\/$/, '').split('/').at(-1) || 'objeto');
  });
}
function exportArchive(path = '') {
  const name = bucket.value;
  return work(async current => {
    const params = new URLSearchParams({bucket: name, prefix: path});
    const file = await api('/minio-manager/backup?' + params, {responseType: 'blob'});
    if (current()) saveDownload(file, name + '.zip');
  });
}
function restoreArchive() {
  const operation = archiveForm.value;
  return work(async current => {
    if (operation.file.size > availability.value.archive_limit) throw new Error('Selecione um ZIP de até 512 MiB.');
    const body = new FormData();
    body.set('bucket', bucket.value);
    body.set('prefix', operation.prefix);
    body.set('file', operation.file);
    const result = await api('/minio-manager/restore', {method: 'POST', body});
    if (!current()) return;
    archiveForm.value = null;
    await loadObjects(bucket.value, prefix.value, [null], current);
    if (!current()) return;
    section.value = 'transferencias';
    notify(result.imported + ' objeto(s) importado(s). ' + result.existing + ' já existente(s).');
  });
}
function copyObject() {
  const {source, targetBucket, targetKey} = copyForm.value;
  return work(async current => {
    await request('/copy-object', {bucket: bucket.value, key: source, target_bucket: targetBucket, target_key: targetKey});
    if (!current()) return;
    copyForm.value = null;
    notify('Objeto copiado.');
    if (targetBucket === bucket.value) await loadObjects(bucket.value, prefix.value, [null], current);
  });
}
async function removeObject(key, versionId = null) {
  if (!await ask({
    title: versionId ? 'Excluir versão?' : 'Excluir objeto?',
    message: versionId ? 'A versão selecionada de “' + key + '” será removida do bucket.'
      : 'Confirme a exclusão de “' + key + '”. Em um bucket versionado, isso pode criar um marcador de exclusão.',
    confirmLabel: versionId ? 'Excluir versão' : 'Excluir objeto', danger: true,
  })) return;
  await work(async current => {
    await request('/delete-object', { bucket: bucket.value, key, version_id: versionId, confirmation: key });
    if (!current()) return;
    details.value = null;
    notify(versionId ? 'Versão excluída.' : 'Objeto excluído.');
    if (versionId) await fetchVersions(key, null, current);
    else await loadObjects(bucket.value, prefix.value, [null], current);
  });
}
async function removeSelection() {
  const keys = [...selection.value];
  const target = bucket.value;
  const confirmation = await ask({title: 'Excluir objetos selecionados?',
    message: 'Serão removidos ' + keys.length + ' objeto(s) de “' + target + '”.',
    inputLabel: 'Digite o nome do bucket', required: true, confirmLabel: 'Excluir objetos', danger: true});
  if (!confirmation) return;
  await work(async current => {
    const result = await request('/delete-objects', {bucket: target, keys, confirmation});
    if (!current()) return;
    await loadObjects(target, prefix.value, [null], current);
    if (!current()) return;
    notify(result.deleted.length + ' objeto(s) removido(s).');
    if (result.errors.length) error.value = result.errors.map(item => item.key + ' · ' + item.code).join('\n');
  });
}
async function updateVersioning(value) {
  const enabling = value === 'Enabled';
  if (!await ask({
    title: enabling ? 'Ativar versionamento?' : 'Suspender versionamento?',
    message: 'O versionamento do bucket “' + bucket.value + '” será ' + (enabling ? 'ativado.' : 'suspenso.'),
    confirmLabel: enabling ? 'Ativar' : 'Suspender',
  })) return;
  await work(async current => {
    const data = await request('/versioning-action', { bucket: bucket.value, status: value });
    if (current()) { settings.value = data; notify('Versionamento atualizado.'); }
  });
}
</script>

<template>
  <div class="view minio-manager">
    <header class="view-heading" :class="{'minio-embedded-heading': embedded}">
      <h2 v-if="embedded">Buckets e objetos</h2><h1 v-else>Buckets MinIO</h1>
      <button class="button" :disabled="busy" @click="initialize"><Icon name="refresh"/> Atualizar</button>
    </header>
    <p v-if="error && !form && !archiveForm && !copyForm" class="message error minio-errors" role="alert">{{ error }}</p>
    <section v-if="availability?.available === false" class="panel panel-body">
      Configure o endpoint MinIO da instalação para usar o gerenciador.
    </section>
    <div v-else-if="busy && !buckets" class="panel loading-line" role="status"><Icon name="loading"/> Carregando buckets…</div>
    <section v-else-if="buckets" class="minio-layout">
      <aside class="panel panel-body minio-catalog" aria-label="Catálogo de buckets">
        <div class="minio-toolbar minio-spread"><h2>Buckets</h2>
          <button class="icon-button" title="Atualizar buckets" aria-label="Atualizar buckets" :disabled="busy" @click="work(loadBuckets)"><Icon name="refresh"/></button>
          <button class="icon-button" v-if="isAdmin" title="Criar bucket" aria-label="Criar bucket" :disabled="busy" @click="openForm('bucket')"><Icon name="plus"/></button>
        </div>
        <label v-if="buckets.length">Bucket selecionado
          <select :value="bucket" :disabled="busy" @change="event => work(current => loadObjects(event.target.value, '', [null], current))">
            <option value="" disabled>Selecione</option>
            <option v-for="item in buckets" :key="item.name" :value="item.name">{{ item.name }}{{ item.operational ? ' · Escritura' : '' }}</option>
          </select>
        </label>
        <p v-else>Nenhum bucket disponível.</p>
        <p v-if="active">Criado em {{ date(active.created_at) }}</p>
        <label v-if="writable && !active.operational">Empresa vinculada
          <select :value="active.company_id || ''" :disabled="busy" @change="bindCompany($event.target.value)">
            <option value="">Sem vínculo</option>
            <option v-for="c in state.companies" :key="c.id" :value="c.id">{{ c.name }}</option>
          </select>
        </label>
        <button v-if="writable" class="button danger" :disabled="busy" @click="removeBucket">Excluir bucket vazio</button>
      </aside>

      <div class="panel panel-body minio-content">
        <nav class="segmented minio-tabs" aria-label="Visões do MinIO">
          <button v-for="[key,label] in [['objetos','Objetos'],['versionamento','Versionamento'],...(isAdmin ? [['transferencias','Transferências'], ['historico','Histórico']] : [])]" :key="key"
            :class="{selected: section === key}" :aria-pressed="section === key"
            :disabled="busy || (key !== 'historico' && !active)" @click="openSection(key)">{{ label }}</button>
        </nav>
        <p v-if="busy" class="minio-meta" role="status">Executando operação…</p>

        <section v-if="section === 'objetos' && active">
          <div class="minio-toolbar minio-spread">
            <h2 class="minio-path">{{ bucket }}<span v-if="prefix"> / {{ prefix }}</span></h2>
            <div v-if="writable" class="minio-toolbar">
              <button class="button" :disabled="busy" @click="openForm('folder')"><Icon name="folder"/> Nova pasta</button>
              <button class="button primary" :disabled="busy" @click="openForm('upload')"><Icon name="import"/> Enviar arquivos</button>
            </div>
          </div>
          <form class="minio-toolbar minio-filter" @submit.prevent="openFolder(search)">
            <button class="button" type="button" :disabled="busy || !prefix" @click="parent"><Icon name="left"/> Pasta anterior</button>
            <label>Prefixo<input v-model="search" maxlength="1024" placeholder="Exemplo: documentos/"></label>
            <button class="button" :disabled="busy">Buscar</button>
          </form>
          <div v-if="selection.length" class="minio-toolbar">
            <span role="status">{{ selection.length }} selecionado(s)</span>
            <button class="button danger" :disabled="busy" @click="removeSelection">Excluir selecionados</button>
          </div>
          <div class="table-scroll">
            <table><thead><tr>
              <th v-if="writable"><input type="checkbox" aria-label="Selecionar objetos desta página" :checked="allSelected"
                :disabled="busy || !selectable.length" @change="selection = $event.target.checked ? [...selectable] : []"></th>
              <th>Nome</th><th>Tamanho</th><th>Modificado</th><th>Ações</th></tr></thead>
              <tbody>
                <tr v-for="item in folders" :key="'folder:' + item">
                  <td v-if="writable"></td>
                  <td><button class="button" :disabled="busy" @click="openFolder(item)"><Icon name="folder"/> {{ item.slice(prefix.length) }}</button></td><td>—</td><td>—</td><td></td>
                </tr>
                <tr v-for="item in objects" :key="'object:' + item.key">
                  <td v-if="writable">
                    <input v-if="!item.key.endsWith('/')" v-model="selection" type="checkbox" :value="item.key"
                      :aria-label="'Selecionar ' + item.key" :disabled="busy">
                  </td>
                  <td class="minio-path">{{ item.key === prefix ? 'Marcador da pasta' : item.key.slice(prefix.length) }}</td>
                  <td>{{ bytes(item.size) }}</td><td>{{ date(item.modified_at) }}</td>
                  <td><div class="minio-toolbar">
                    <button class="icon-button" aria-label="Detalhes do objeto" title="Detalhes" :disabled="busy" @click="inspect(item.key)"><Icon name="info"/></button>
                    <button class="icon-button" aria-label="Baixar objeto" title="Baixar" :disabled="busy" @click="download(item.key)"><Icon name="download"/></button>
                    <button class="icon-button" aria-label="Ver versões do objeto" title="Versões" :disabled="busy" @click="showVersions(item.key)"><Icon name="layers"/></button>
                    <button v-if="writable && !item.key.endsWith('/')" class="button small" :disabled="busy" @click="copyForm = {source: item.key, targetBucket: bucket, targetKey: item.key + '.copia'}">Copiar</button>
                    <button v-if="writable" class="icon-button" aria-label="Excluir objeto" title="Excluir" :disabled="busy" @click="removeObject(item.key)"><Icon name="trash"/></button>
                  </div></td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-if="!folders.length && !objects.length">Nenhum objeto neste prefixo.</p>
          <div class="minio-toolbar minio-footer"><button class="button" :disabled="busy || pageCursors.length <= 1" @click="paginate(false)">Anterior</button>
            <span>Página {{ pageCursors.length }}</span><button class="button" :disabled="busy || !nextCursor" @click="paginate(true)">Próxima</button>
          </div>
          <form class="minio-toolbar minio-filter" @submit.prevent="showVersions(keyLookup)">
            <label>Chave de um objeto<input v-model="keyLookup" maxlength="1024" placeholder="Chave completa"></label>
            <button class="button" :disabled="busy || !keyLookup">Consultar versões</button>
          </form>
        </section>

        <section v-if="section === 'versionamento' && settings">
          <h2>Versionamento de {{ bucket }}</h2>
          <p>{{ {Enabled:'Ativo',Suspended:'Suspenso',Disabled:'Desativado'}[settings.status] || settings.status }}</p>
          <button v-if="writable" class="button" :disabled="busy" @click="updateVersioning(settings.status === 'Enabled' ? 'Suspended' : 'Enabled')">
            {{ settings.status === 'Enabled' ? 'Suspender versionamento' : 'Ativar versionamento' }}
          </button>
        </section>

        <section v-if="section === 'versoes' && versions">
          <div class="minio-toolbar minio-spread"><h2 class="minio-path">{{ versions.key }}</h2>
            <button class="button" @click="openSection('objetos')" :disabled="busy">Voltar aos objetos</button>
          </div>
          <p v-if="!versions.items.length">Nenhuma versão encontrada.</p>
          <div v-else class="table-scroll"><table>
            <thead><tr><th>Versão</th><th>Estado</th><th>Tamanho</th><th>Modificado</th><th>Ações</th></tr></thead>
            <tbody><tr v-for="item in versions.items" :key="item.version_id">
              <td class="mono">{{ item.version_id }}</td><td>{{ item.deleted ? 'Marcador de exclusão' : item.latest ? 'Atual' : 'Anterior' }}</td>
              <td>{{ bytes(item.size) }}</td><td>{{ date(item.modified_at) }}</td>
              <td><div class="minio-toolbar">
                <button v-if="!item.deleted" class="icon-button" aria-label="Baixar versão" title="Baixar versão" :disabled="busy" @click="download(versions.key, item.version_id)"><Icon name="download"/></button>
                <button v-if="writable" class="icon-button" aria-label="Excluir versão" title="Excluir versão" :disabled="busy" @click="removeObject(versions.key, item.version_id)"><Icon name="trash"/></button>
              </div></td>
            </tr></tbody>
          </table></div>
          <button v-if="versions.cursor" class="button" :disabled="busy" @click="showVersions(versions.key, versions.cursor)">Mais versões</button>
        </section>

        <section v-if="section === 'transferencias' && active">
          <h2>Transferências de {{ bucket }}</h2>
          <p>O ZIP inclui os objetos atuais. Limites de 2.000 entradas, 512 MiB no conjunto e 24 MiB por objeto.</p>
          <div class="minio-toolbar">
            <button class="button" :disabled="busy" @click="exportArchive()"><Icon name="download"/> Exportar bucket (.zip)</button>
            <button v-if="prefix" class="button" :disabled="busy" @click="exportArchive(prefix)"><Icon name="download"/> Exportar prefixo atual</button>
            <button class="button primary" :disabled="busy" @click="archiveForm = {prefix, file: null}"><Icon name="import"/> Importar ZIP</button>
          </div>
        </section>

        <section v-if="section === 'historico'">
          <h2>Alterações no MinIO</h2>
          <p v-if="!history.length">Nenhuma alteração registrada.</p>
          <div v-else class="table-scroll"><table><thead><tr><th>Data</th><th>Operador</th><th>Bucket</th><th>Operação</th><th>Estado</th></tr></thead>
            <tbody><tr v-for="item in history" :key="item.id"><td>{{ date(item.created_at) }}</td><td>{{ item.actor }}</td>
              <td>{{ item.bucket }}</td><td>{{ item.details.operation }}</td><td>{{ item.action }}</td></tr></tbody>
          </table></div>
        </section>
      </div>
    </section>

    <BaseModal v-if="form" :title="formTitle" narrow @close="!busy && (form = null)">
      <form id="minio-action" class="minio-form" @submit.prevent="submitForm">
        <label v-if="form.kind === 'upload'">Arquivos de até {{ limitLabel }} cada<input type="file" multiple required :disabled="busy" @change="chooseFiles"></label>
        <label>{{ {bucket:'Nome do bucket',folder:'Prefixo da pasta',upload:form.files.length === 1 ? 'Chave do objeto' : 'Pasta de destino'}[form.kind] }}
          <input v-model="form.value" :maxlength="form.kind === 'bucket' ? 63 : 1024" :disabled="busy"
            :required="form.kind !== 'upload' || form.files.length === 1">
        </label>
        <progress v-if="uploads" :value="uploads.current" :max="uploads.total" aria-label="Progresso do envio"></progress>
        <p v-if="error" class="message error minio-errors" role="alert">{{ error }}</p>
      </form>
      <template #footer><button class="button" :disabled="busy" @click="form = null">Cancelar</button>
        <button class="button primary" form="minio-action" :disabled="busy || (form.kind === 'upload' && !form.files.length)">{{ form.kind === 'upload' ? 'Enviar' : 'Criar' }}</button></template>
    </BaseModal>

    <BaseModal v-if="copyForm" title="Copiar objeto" :subtitle="copyForm.source" narrow @close="!busy && (copyForm = null)">
      <form id="minio-copy-form" class="minio-form" @submit.prevent="copyObject">
        <label>Bucket de destino<select v-model="copyForm.targetBucket">
          <option v-for="item in buckets" :key="item.name" :value="item.name">{{ item.name }}</option>
        </select></label>
        <label>Chave de destino<input v-model="copyForm.targetKey" maxlength="1024" required></label>
        <p v-if="error" class="message error" role="alert">{{ error }}</p>
      </form>
      <template #footer><button class="button" :disabled="busy" @click="copyForm = null">Cancelar</button>
        <button class="button primary" form="minio-copy-form" :disabled="busy || !copyForm.targetKey">Copiar</button></template>
    </BaseModal>

    <BaseModal v-if="archiveForm" title="Importar ZIP" :subtitle="bucket" narrow @close="!busy && (archiveForm = null)">
      <form id="minio-archive-form" class="minio-form" @submit.prevent="restoreArchive">
        <label>Arquivo ZIP<input type="file" accept=".zip,application/zip" required @change="archiveForm.file = $event.target.files[0]"></label>
        <label>Pasta de destino<input v-model="archiveForm.prefix" maxlength="1024" placeholder="Raiz do bucket"></label>
        <p>Arquivos já existentes serão preservados.</p>
        <p v-if="error" class="message error" role="alert">{{ error }}</p>
      </form>
      <template #footer><button class="button" :disabled="busy" @click="archiveForm = null">Cancelar</button>
        <button class="button primary" form="minio-archive-form" :disabled="busy || !archiveForm.file">Importar</button></template>
    </BaseModal>

    <BaseModal v-if="details" title="Detalhes do objeto" :subtitle="bucket" narrow @close="details = null">
      <dl class="minio-details">
        <dt>Chave</dt><dd>{{ details.key }}</dd><dt>Tipo</dt><dd>{{ details.type || '—' }}</dd>
        <dt>Tamanho</dt><dd>{{ bytes(details.size) }}</dd><dt>Modificado</dt><dd>{{ date(details.modified_at) }}</dd>
        <dt>ETag</dt><dd>{{ details.etag || '—' }}</dd><dt>Versão</dt><dd>{{ details.version_id || '—' }}</dd>
      </dl>
      <template #footer><button class="button" @click="details = null">Fechar</button></template>
    </BaseModal>
  </div>
</template>

<style scoped>
.minio-embedded-heading { margin-bottom: 12px; }
.minio-layout { display:grid; grid-template-columns:minmax(12rem, 15rem) minmax(0, 1fr); gap:12px; align-items:start; }
.minio-layout .panel-body { padding:14px; }
.minio-content th, .minio-content td { padding:7px 10px; }
.minio-content .table-scroll { border:1px solid var(--line); border-radius:6px; }
.minio-errors { white-space:pre-wrap; }
.minio-content, .minio-catalog { min-width:0; }
.minio-catalog, .minio-form { display:grid; gap:.75rem; }
.minio-toolbar { display:flex; gap:.55rem; align-items:center; flex-wrap:wrap; }
.minio-toolbar h2, .minio-catalog p { margin:0; }
.minio-spread { justify-content:space-between; }
.minio-tabs { margin-bottom:12px; }
.minio-meta { color:var(--muted, #555); font-size:.875rem; }
.minio-filter { align-items:end; margin:12px 0; }
.minio-filter label { min-width:min(12rem, 100%); flex:1; }
.minio-footer { margin-top:.75rem; }
.minio-path, .minio-details dd { overflow-wrap:anywhere; }
.minio-details { margin:0; }
.minio-details dt { font-weight:600; }
.minio-details dd { margin:.15rem 0 .65rem; }
@media (max-width:850px) { .minio-layout { grid-template-columns:minmax(0,1fr); } }
</style>
