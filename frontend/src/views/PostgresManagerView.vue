<script setup>
import { computed, onDeactivated, onActivated, reactive, ref, watch } from 'vue';
import BaseModal from '../components/BaseModal.vue';
import Icon from '../components/Icon.vue';
import { api, ask, notify, saveDownload, state } from '../lib/workspace';

const kinds = {
  table: 'Tabela', partitioned: 'Tabela particionada', view: 'Visão', materialized: 'Visão materializada',
  foreign: 'Tabela externa', sequence: 'Sequência', index: 'Índice', function: 'Função',
  procedure: 'Procedimento', type: 'Tipo',
};
const objectGroups = [
  { label: 'Tabelas', kinds: ['table', 'partitioned', 'foreign'] },
  { label: 'Visões', kinds: ['view', 'materialized'] },
  { label: 'Índices', kinds: ['index'] },
  { label: 'Sequências', kinds: ['sequence'] },
  { label: 'Rotinas', kinds: ['function', 'procedure'] },
  { label: 'Tipos', kinds: ['type'] },
];
const availability = ref(null);
const isAdmin = computed(() => !!availability.value?.admin);
const cluster = ref(null), database = ref(''), schema = ref(''), schemas = ref([]), info = ref(null);
const objects = ref([]), selected = ref(null), detail = ref(null), filter = ref(''), objectLimit = ref(false);
const visibleCount = ref(200);
const editorGutter = ref(null);
const section = ref('estrutura'), grid = ref(null), dataPage = ref(1);
const server = ref(null), history = ref([]);
const busy = ref(false), error = ref(''), actionForm = ref(null), rowForm = ref(null);
const restoreForm = ref(null), catalogForm = ref(null);
const previousDatabase = ref('');
const workspaces = reactive(new Map());
let nextQueryId = 0;
let connectionGeneration = 0;

const workspace = computed(() => workspaces.get(database.value));
const queryTab = computed(() => workspace.value?.tabs.find(tab => tab.id === workspace.value.active));
function queryValue(property, fallback) {
  return computed({
    get: () => queryTab.value?.[property] ?? fallback,
    set: value => { if (queryTab.value) queryTab.value[property] = value; },
  });
}
const statement = queryValue('statement', ''), mode = queryValue('mode', 'read'), result = queryValue('result', null);
const lineNumbers = computed(() => Array.from({length: statement.value.split('\n').length},
  (_, index) => index + 1).join('\n'));
watch(() => state.session?.user?.id, () => {
  workspaces.clear();
  previousDatabase.value = '';
});
function addQuery() {
  const current = workspace.value;
  if (!current || current.tabs.length >= 8) return;
  const id = ++nextQueryId;
  current.tabs.push({id, label: 'Consulta ' + current.sequence++, statement: '', mode: 'read', result: null});
  current.active = id;
}
function closeQuery(id) {
  const current = workspace.value;
  const index = current.tabs.findIndex(tab => tab.id === id);
  current.tabs.splice(index, 1);
  if (!current.tabs.length) addQuery();
  else if (current.active === id) current.active = current.tabs[Math.max(0, index - 1)].id;
}

const activeDb = computed(() => cluster.value?.databases.find(item => item.name === database.value));
const protectedDb = computed(() => database.value === availability.value?.active_database);
const canManageSchema = computed(() => isAdmin.value && schema.value && !schema.value.startsWith('pg_')
  && schema.value !== 'information_schema' && !(protectedDb.value && schema.value === availability.value?.active_schema));
const canManageObject = computed(() => canManageSchema.value
  && ['table', 'partitioned', 'view', 'materialized', 'sequence'].includes(selected.value?.kind));
const visibleObjects = computed(() => {
  const term = filter.value.trim().toLocaleLowerCase();
  return objects.value.filter(item => [item.name, kinds[item.kind], item.signature]
    .some(value => value?.toLocaleLowerCase().includes(term)));
});
const groupedObjects = computed(() => objectGroups.map(group => ({
  ...group, items: visibleObjects.value.filter(item => group.kinds.includes(item.kind)),
})).filter(group => group.items.length));
watch(filter, () => { visibleCount.value = 200; });
const canBrowse = computed(() => ['table', 'partitioned', 'view', 'materialized', 'foreign', 'sequence']
  .includes(selected.value?.kind));
const canEditRows = computed(() => isAdmin.value && ['table', 'partitioned', 'foreign'].includes(selected.value?.kind));
const canOpenRowEditor = computed(() => isAdmin.value && ['table', 'partitioned'].includes(selected.value?.kind));
const canEditExisting = computed(() => canOpenRowEditor.value && grid.value?.row_versions && !grid.value.truncated);

function request(path, body = {}) {
  return api('/postgres-manager' + path, { method: 'POST', body });
}

async function work(callback) {
  if (busy.value) return;
  const generation = connectionGeneration;
  busy.value = true;
  error.value = '';
  try { await callback(() => generation === connectionGeneration); }
  catch (err) { if (generation === connectionGeneration) error.value = err.message; }
  finally { if (generation === connectionGeneration) busy.value = false; }
}

function disconnect() {
  connectionGeneration += 1;
  busy.value = false;
  cluster.value = null;
  database.value = '';
  schema.value = '';
  schemas.value = [];
  info.value = null;
  objects.value = [];
  selected.value = null;
  detail.value = null;
  grid.value = null;
  history.value = [];
  server.value = null;
  section.value = 'estrutura';
  actionForm.value = null;
  restoreForm.value = null;
  rowForm.value = null;
  catalogForm.value = null;
  error.value = '';
}
onDeactivated(disconnect);
function initialize() {
  return work(async current => {
    const firstLoad = !cluster.value;
    const data = await api('/postgres-manager');
    if (!current()) return;
    availability.value = data;
    if (data.available) await loadCluster(current);
    if (current() && firstLoad && data.admin && cluster.value?.sql_available && database.value) {
      section.value = 'sql';
    }
  });
}
onActivated(initialize);

async function bindCompany(id) {
  const name = database.value;
  await work(async current => {
    await api('/postgres-manager/company', {method:'PUT', body:{database:name, company_id:id ? Number(id) : null}});
    if (current()) activeDb.value.company_id = id ? Number(id) : null;
  });
}

async function loadCluster(current) {
  const data = await request('/cluster');
  if (!current()) return;
  cluster.value = data;
  const desired = data.databases.find(item => item.name === (database.value || previousDatabase.value) && item.connect)
    || data.databases.find(item => item.name === availability.value.active_database && item.connect)
    || data.databases.find(item => item.connect);
  if (desired) await loadDatabase(desired.name, current);
}
async function loadDatabase(name, current) {
  const data = await request('/database', { database: name });
  if (!current()) return;
  database.value = name;
  previousDatabase.value = name;
  if (isAdmin.value && !workspace.value) {
    if (workspaces.size >= 6) workspaces.delete(workspaces.keys().next().value);
    workspaces.set(name, {tabs: [], active: null, sequence: 1});
    addQuery();
  }
  info.value = data.info;
  schemas.value = data.schemas;
  server.value = null;
  const access = data.schemas.filter(item => item.access);
  const desired = access.find(item => item.name === schema.value)
    || access.find(item => item.name === availability.value.active_schema)
    || access.find(item => !item.system) || access[0];
  await loadSchema(desired?.name || '', current);
}
async function loadSchema(name, current) {
  const data = name ? await request('/objects', { database: database.value, schema_name: name }) : { items: [] };
  if (!current()) return;
  schema.value = name;
  objects.value = data.items;
  objectLimit.value = data.truncated;
  selected.value = null;
  filter.value = '';
  visibleCount.value = 200;
  detail.value = null;
  grid.value = null;
  dataPage.value = 1;
}
function objectTarget(item) {
  return { database: database.value, schema_name: schema.value, oid: item.oid, kind: item.kind };
}
function selectObject(item) {
  return work(async current => {
    const data = await request('/detail', objectTarget(item));
    if (!current()) return;
    selected.value = item;
    detail.value = data;
    grid.value = null;
    dataPage.value = 1;
    section.value = 'estrutura';
  });
}
function browse(page = 1) {
  return work(current => browsePage(page, current));
}
async function browsePage(page, current) {
  if (!canBrowse.value) return;
  const data = await request('/data', { ...objectTarget(selected.value), page });
  if (!current()) return;
  grid.value = data;
  dataPage.value = page;
  section.value = 'dados';
}
function openSection(name) {
  section.value = name;
  if (name === 'servidor') return work(async current => {
    const data = await request('/server');
    if (current()) server.value = data;
  });
  if (name === 'historico') return work(async current => {
    const data = await api('/postgres-manager/history');
    if (current()) history.value = data.items;
  });
}
function openCatalogForm(resource, action) {
  error.value = '';
  const name = resource === 'schema' ? schema.value : selected.value.name;
  catalogForm.value = {resource, action, name: action === 'create' ? '' : name};
}
function submitCatalog() {
  const form = catalogForm.value;
  const name = form.name.trim();
  return work(async current => {
    if (form.resource === 'schema') {
      const data = await request('/schema-action', {database: database.value, schema_name: form.action === 'create' ? name : schema.value,
        action: form.action, new_name: form.action === 'rename' ? name : null});
      if (!current()) return;
      schema.value = data.name;
      await loadDatabase(database.value, current);
    } else {
      const item = selected.value;
      await request('/relation-action', {...objectTarget(item), action: 'rename', new_name: name});
      await loadSchema(schema.value, current);
    }
    if (!current()) return;
    catalogForm.value = null;
    notify('Catálogo atualizado.');
  });
}
async function removeCatalogItem(resource) {
  const item = selected.value;
  const name = resource === 'schema' ? schema.value : item.name;
  const confirmation = await ask({title: 'Excluir ' + (resource === 'schema' ? 'schema?' : 'objeto?'),
    message: 'A exclusão de “' + name + '” exige que não haja objetos dependentes.',
    inputLabel: 'Digite o nome para confirmar', required: true, confirmLabel: 'Excluir', danger: true});
  if (!confirmation) return;
  await work(async current => {
    if (resource === 'schema') {
      await request('/schema-action', {database: database.value, schema_name: name, action: 'drop', confirmation});
      await loadDatabase(database.value, current);
    } else {
      await request('/relation-action', {...objectTarget(item), action: 'drop', confirmation});
      await loadSchema(schema.value, current);
    }
    if (current()) notify('Catálogo atualizado.');
  });
}
function quoteIdentifier(value) { return '"' + value.replaceAll('"', '""') + '"'; }
function sample(kind) {
  const sch = quoteIdentifier(schema.value || 'public');
  const obj = sch + '.' + quoteIdentifier(selected.value?.name || 'minha_tabela');
  const writableColumns = detail.value?.columns?.filter(column => !column.generated && column.identity !== 'a');
  const column = quoteIdentifier(writableColumns?.find(item => !detail.value.primary_key.includes(item.name))?.name
    || writableColumns?.[0]?.name || 'nome');
  const keys = detail.value?.primary_key?.length ? detail.value.primary_key : ['id'];
  const predicates = keys.map((key, index) => quoteIdentifier(key) + ' = <chave_' + (index + 1) + '>').join('\n  AND ');
  const examples = {
    select: ['read', 'SELECT *\nFROM ' + obj + '\nLIMIT 100;'],
    plan: ['read', 'EXPLAIN (FORMAT TEXT)\nSELECT *\nFROM ' + obj + ';'],
    schema: ['write', 'CREATE SCHEMA meu_schema;'],
    table: ['write', 'CREATE TABLE ' + sch + '.minha_tabela (\n  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,\n  nome text NOT NULL\n);'],
    column: ['write', 'ALTER TABLE ' + obj + '\nADD COLUMN descricao text;'],
    insert: ['write', 'INSERT INTO ' + obj + (writableColumns?.length === 0 ? '\nDEFAULT VALUES' : ' (' + column + ')\nVALUES (<valor>)') + '\nRETURNING *;'],
    update: ['write', 'UPDATE ' + obj + '\nSET ' + column + ' = <novo_valor>\nWHERE ' + predicates + '\nRETURNING *;'],
    delete: ['write', 'DELETE FROM ' + obj + '\nWHERE ' + predicates + '\nRETURNING *;'],
    grant: ['write', 'GRANT SELECT ON ' + obj + ' TO nome_do_papel;'],
    vacuum: ['maintenance', 'VACUUM (ANALYZE) ' + obj + ';'],
  };
  [mode.value, statement.value] = examples[kind];
  result.value = null;
  section.value = 'sql';
}
async function executeSql(selection) {
  const sql = selection?.trim() || statement.value.trim();
  const target = database.value, targetSchema = schema.value, executionMode = mode.value;
  if (!sql || !target || busy.value) return;
  if (executionMode !== 'read' && !await ask({
    title: 'Executar instrução PostgreSQL?', message: 'O comando será executado na base “' + target + '”. Confira a instrução e o destino.',
    confirmLabel: 'Executar instrução', danger: true,
  })) return;
  await work(async current => {
    result.value = null;
    const data = await request('/query', { database: target, schema_name: targetSchema || null, statement: sql, mode: executionMode });
    if (current()) result.value = data;
  });
}
function runSelection(event) {
  const field = event.target;
  return executeSql(field.value.slice(field.selectionStart, field.selectionEnd));
}
function syncEditorGutter(event) {
  if (editorGutter.value) editorGutter.value.scrollTop = event.target.scrollTop;
}
async function loadSqlFile(event) {
  const file = event.target.files[0];
  event.target.value = '';
  if (!file) return;
  await work(async current => {
    if (file.size > 65536) throw new Error('Selecione um arquivo SQL de até 64 KiB.');
    const sql = await file.text();
    if (current()) {
      statement.value = sql;
      result.value = null;
    }
  });
}
function downloadBackup() {
  const name = database.value;
  return work(async current => {
    const dump = await api('/postgres-manager/backup?' + new URLSearchParams({database: name}), {responseType: 'blob'});
    if (current()) saveDownload(dump, name + '.dump');
  });
}
function restoreBackup() {
  const target = restoreForm.value;
  return work(async current => {
    if (target.file.size > availability.value.transfer_limit) throw new Error('Selecione um arquivo de até 1 GiB.');
    const body = new FormData();
    body.set('database', target.database.trim());
    body.set('file', target.file);
    const restored = await api('/postgres-manager/restore', {method: 'POST', body});
    if (!current()) return;
    restoreForm.value = null;
    database.value = restored.name;
    await loadCluster(current);
    notify('Novo banco restaurado.');
  });
}
function exportTable() {
  const target = objectTarget(selected.value);
  const filename = selected.value.name + '.csv';
  return work(async current => {
    const file = await api('/postgres-manager/export-csv', {method: 'POST', body: target, responseType: 'blob'});
    if (current()) saveDownload(file, filename);
  });
}
async function importTable(event) {
  const file = event.target.files[0];
  event.target.value = '';
  if (!file || !await ask({
    title: 'Importar registros CSV?',
    message: 'Os registros serão inseridos em ' + schema.value + '.' + selected.value.name + '. Use UTF-8, vírgula e cabeçalho igual ao CSV exportado.',
    confirmLabel: 'Importar CSV',
  })) return;
  const body = new FormData();
  for (const [key, value] of Object.entries(objectTarget(selected.value))) body.set(key, value);
  body.set('file', file);
  await work(async current => {
    const result = await api('/postgres-manager/import-csv', {method: 'POST', body});
    if (!current()) return;
    notify(result.rows + ' registro(s) importado(s).');
    await browsePage(dataPage.value, current);
  });
}
async function submitDatabase() {
  const form = actionForm.value;
  if (!form || busy.value) return;
  await work(async current => {
    const data = await request('/database-action', { database: database.value, action: form.action, name: form.name.trim() });
    if (!current()) return;
    database.value = data.name;
    actionForm.value = null;
    notify(form.action === 'create' ? 'Base criada.' : 'Base renomeada.');
    await loadCluster(current);
  });
}
async function dropDatabase() {
  const name = database.value;
  const confirmation = await ask({
    title: 'Excluir base PostgreSQL?', message: 'Todos os dados da base “' + name + '” serão excluídos.',
    inputLabel: 'Digite o nome exato da base', required: true, confirmLabel: 'Excluir base', danger: true,
  });
  if (!confirmation) return;
  await work(async current => {
    await request('/database-action', { database: name, action: 'drop', name, confirmation });
    if (!current()) return;
    database.value = '';
    notify('Base excluída.');
    await loadCluster(current);
  });
}
function rowIdentity(index) {
  const record = grid.value.rows[index];
  const key = Object.fromEntries(detail.value.primary_key.map(name =>
    [name, record[grid.value.columns.indexOf(name)]]));
  return { key, version: grid.value.row_versions[index] };
}
function openRow(index = null) {
  const existing = index !== null;
  const columns = detail.value.columns.filter(column => !column.generated && column.identity !== 'a'
    && (!existing || !detail.value.primary_key.includes(column.name)));
  const fields = columns.map(column => {
    const original = existing ? grid.value.rows[index][grid.value.columns.indexOf(column.name)] : null;
    return { ...column, original, value: original ?? '', nullValue: existing && original === null,
      useDefault: !existing && (column.nullable || !!column.identity || column.default !== null) };
  });
  error.value = '';
  rowForm.value = { action: existing ? 'update' : 'insert', fields, ...(existing ? rowIdentity(index) : {}) };
}
function saveRow() {
  const form = rowForm.value;
  if (!form) return;
  return work(async current => {
    const values = Object.fromEntries(form.fields.filter(field => !field.useDefault && (form.action === 'insert'
      || (field.nullValue ? null : field.value) !== field.original))
      .map(field => [field.name, field.nullValue ? null : field.value]));
    await request('/row', { ...objectTarget(selected.value), action: form.action, values, key: form.key, version: form.version });
    if (!current()) return;
    rowForm.value = null;
    notify('Registro salvo.');
    await browsePage(dataPage.value, current);
  });
}
async function removeRow(index) {
  const identity = rowIdentity(index);
  if (!await ask({ title: 'Excluir registro?', message: 'Confirme a exclusão do registro selecionado.',
    confirmLabel: 'Excluir registro', danger: true })) return;
  await work(async current => {
    await request('/row', { ...objectTarget(selected.value), ...identity, action: 'delete' });
    if (!current()) return;
    notify('Registro excluído.');
    await browsePage(dataPage.value, current);
  });
}
function downloadGrid(data) {
  const escape = value => {
    let text = value == null ? '' : String(value);
    if (/^\s*[=+@-]/.test(text) && !/^-?\d+(?:\.\d+)?$/.test(text)) text = "'" + text;
    return '"' + text.replaceAll('"', '""') + '"';
  };
  const csv = [data.columns, ...data.rows].map(row => row.map(escape).join(';')).join('\r\n');
  saveDownload(new Blob(['\ufeff', csv], { type: 'text/csv;charset=utf-8' }), 'consulta-postgresql.csv');
}
</script>

<template>
  <div class="view pg-manager">
    <header class="view-heading">
      <div><h1>Bases de dados</h1><p v-if="cluster">PostgreSQL {{ cluster.version }} · {{ cluster.role.name }}</p></div>
      <button class="button" :disabled="busy" @click="initialize"><Icon name="refresh"/> Atualizar</button>
    </header>
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <section v-if="availability?.available === false" class="panel panel-body">
      O gerenciador está disponível em instalações com PostgreSQL.
    </section>
    <section v-else-if="cluster" class="pg-layout">
      <aside class="panel panel-body pg-catalog" aria-label="Catálogo PostgreSQL">
        <div class="pg-toolbar">
          <h2>Catálogo</h2>
          <button class="icon-button" title="Atualizar catálogo" aria-label="Atualizar catálogo" :disabled="busy" @click="work(loadCluster)"><Icon name="refresh"/></button>
          <button class="icon-button" v-if="isAdmin" title="Criar base" aria-label="Criar base" :disabled="busy || !cluster.role.create_database" @click="actionForm = { action: 'create', name: '' }"><Icon name="plus"/></button>
        </div>
        <label v-if="cluster.databases.length">Base selecionada
          <select :value="database" :disabled="busy" @change="event => work(current => loadDatabase(event.target.value, current))">
            <option v-for="db in cluster.databases" :key="db.name" :value="db.name" :disabled="!db.connect">{{ db.name }}{{ db.name === availability.active_database ? ' · Escritura' : '' }}</option>
          </select>
        </label>
        <p v-if="!cluster.databases.length">Nenhuma base autorizada.</p>
        <p v-if="info" class="pg-meta">{{ activeDb?.owner }} · {{ activeDb?.encoding }} · {{ info.size }}</p>
        <label v-if="isAdmin && activeDb?.connect && !protectedDb && database !== 'postgres'">Empresa vinculada
          <select :value="activeDb.company_id || ''" :disabled="busy" @change="bindCompany($event.target.value)">
            <option value="">Sem vínculo</option>
            <option v-for="c in state.companies" :key="c.id" :value="c.id">{{ c.name }}</option>
          </select>
        </label>
        <div v-if="isAdmin && activeDb?.owned && !protectedDb" class="pg-toolbar">
          <button class="button" :disabled="busy" @click="actionForm = { action: 'rename', name: database }">Renomear</button>
          <button class="button danger" :disabled="busy" @click="dropDatabase">Excluir</button>
        </div>
        <label>Schema
          <select :value="schema" :disabled="busy" @change="event => work(current => loadSchema(event.target.value, current))">
            <option v-for="item in schemas" :key="item.name" :value="item.name" :disabled="!item.access">{{ item.name }}</option>
          </select>
        </label>
        <div v-if="isAdmin && database" class="pg-toolbar">
          <button class="button small" :disabled="busy" @click="openCatalogForm('schema', 'create')">Novo schema</button>
          <button v-if="canManageSchema" class="button small" :disabled="busy" @click="openCatalogForm('schema', 'rename')">Renomear schema</button>
          <button v-if="canManageSchema" class="button small danger" :disabled="busy" @click="removeCatalogItem('schema')">Excluir schema</button>
        </div>
        <label>Filtrar objetos<input v-model="filter" type="search" placeholder="Nome ou tipo"></label>
        <p v-if="objectLimit" class="pg-meta">Exibindo os primeiros 5.000 objetos do schema.</p>
        <p v-if="!visibleObjects.length" class="pg-meta">Nenhum objeto encontrado.</p>
        <div class="pg-objects" :key="database + '/' + schema">
          <details v-for="group in groupedObjects" :key="group.label" :open="group.label === 'Tabelas' || !!filter.trim()">
            <summary><span>{{ group.label }}</span><small>{{ group.items.length }}</small></summary>
            <ul>
              <li v-for="item in group.items.slice(0, visibleCount)" :key="item.kind + ':' + item.oid">
                <button type="button" :aria-pressed="selected?.oid === item.oid && selected?.kind === item.kind"
                  :disabled="busy" @click="selectObject(item)">
                  <strong>{{ item.name }}</strong><small v-if="item.signature">{{ item.signature }}</small>
                </button>
              </li>
              <li v-if="group.items.length > visibleCount">
                <button type="button" :disabled="busy" @click="visibleCount += 200">Exibir mais objetos</button>
              </li>
            </ul>
          </details>
        </div>
      </aside>

      <div class="panel panel-body pg-content">
        <nav class="pg-toolbar pg-tabs" aria-label="Visões do gerenciador">
          <button v-for="[key, label] in [['estrutura', 'Estrutura'], ['dados', 'Dados'], ...(isAdmin ? [['sql', 'SQL'], ['backup', 'Backup e restauração'], ['servidor', 'Servidor'], ['historico', 'Histórico']] : [])]" :key="key"
            class="button" :class="{primary: section === key}" :aria-pressed="section === key" :disabled="busy || (key === 'dados' && !canBrowse)"
            @click="key === 'dados' ? browse() : openSection(key)">{{ label }}</button>
        </nav>
        <p v-if="busy" class="pg-meta" role="status">Executando operação…</p>
        <div v-if="section === 'estrutura' && canManageObject" class="pg-toolbar">
          <button class="button small" :disabled="busy" @click="openCatalogForm('object', 'rename')">Renomear objeto</button>
          <button class="button small danger" :disabled="busy" @click="removeCatalogItem('object')">Excluir objeto</button>
        </div>

        <section v-if="section === 'estrutura'">
          <p v-if="!detail">Selecione um objeto no catálogo para inspecionar sua estrutura.</p>
          <template v-else>
            <div class="pg-toolbar pg-spread"><h2>{{ schema }}.{{ detail.name }}</h2><button v-if="isAdmin && canBrowse && cluster.sql_available" class="button" :disabled="busy" @click="sample('select')">Montar SELECT</button></div>
            <p class="pg-meta">{{ kinds[selected.kind] }} · proprietário {{ detail.owner }}</p>
            <p v-if="detail.comment">{{ detail.comment }}</p>
            <pre v-if="detail.definition" class="pg-code">{{ detail.definition }}</pre>
            <p v-if="detail.labels?.length">{{ detail.labels.join(', ') }}</p>
            <p v-if="detail.base && detail.base !== '-'">Tipo base {{ detail.base }}</p>
            <div v-if="detail.columns?.length" class="table-scroll"><table>
              <thead><tr><th>Coluna</th><th>Tipo</th><th>Aceita NULL</th><th>Padrão</th></tr></thead>
              <tbody><tr v-for="column in detail.columns" :key="column.name"><td>{{ column.name }}</td><td>{{ column.type }}</td>
                <td>{{ column.nullable ? 'Sim' : 'Não' }}</td><td class="mono">{{ column.default || (column.identity ? 'IDENTITY' : '—') }}</td></tr></tbody>
            </table></div>
            <h3 v-if="detail.constraints?.length">Restrições</h3>
            <dl v-if="detail.constraints?.length" class="pg-definitions"><template v-for="item in detail.constraints" :key="item.name"><dt>{{ item.name }}</dt><dd>{{ item.definition }}</dd></template></dl>
            <h3 v-if="detail.indexes?.length">Índices</h3>
            <dl v-if="detail.indexes?.length" class="pg-definitions"><template v-for="item in detail.indexes" :key="item.name"><dt>{{ item.name }}{{ item.valid ? '' : ' · inválido' }}</dt><dd>{{ item.definition }}</dd></template></dl>
          </template>
        </section>

        <p v-if="section === 'sql' && !cluster.sql_available" class="message subtle">
          Configure o papel PostgreSQL do editor SQL no servidor.
        </p>
        <section v-if="section === 'sql' && cluster.sql_available" class="pg-sql-workspace">
          <div class="pg-toolbar pg-spread">
            <div>
              <h2>Editor SQL</h2>
              <p class="pg-meta">{{ database }}<span v-if="schema"> / {{ schema }}</span></p>
            </div>
            <label class="pg-inline">Modelo
              <select value="" @change="event => { sample(event.target.value); event.target.value = ''; }">
                <option value="" disabled>Inserir instrução</option>
                <option v-for="[key, label] in [['select','SELECT'], ['plan','EXPLAIN'], ['schema','CREATE SCHEMA'], ['table','CREATE TABLE'], ['column','ADD COLUMN'], ['insert','INSERT'], ['update','UPDATE'], ['delete','DELETE'], ['grant','GRANT'], ['vacuum','VACUUM']]" :key="key" :value="key">{{ label }}</option>
              </select>
            </label>
          </div>
          <nav v-if="workspace" class="pg-toolbar pg-query-tabs" aria-label="Consultas abertas">
            <div v-for="tab in workspace.tabs" :key="tab.id" class="pg-query-tab">
              <button class="button small" :class="{primary: workspace.active === tab.id}"
                :aria-pressed="workspace.active === tab.id" :disabled="busy" @click="workspace.active = tab.id">{{ tab.label }}</button>
              <button class="icon-button" :aria-label="'Fechar ' + tab.label" :disabled="busy" @click="closeQuery(tab.id)">×</button>
            </div>
            <button class="button small" :disabled="busy || workspace.tabs.length >= 8" @click="addQuery">Nova consulta</button>
          </nav>
          <div class="pg-editor-area">
            <pre ref="editorGutter" class="pg-editor-gutter mono" aria-hidden="true">{{ lineNumbers }}</pre>
            <textarea :key="queryTab?.id" v-model="statement" class="pg-editor mono" aria-label="Instrução SQL"
              placeholder="SELECT current_database();" spellcheck="false" wrap="off" maxlength="65536" rows="12"
              @scroll="syncEditorGutter" @keydown.ctrl.enter.prevent="runSelection" @keydown.meta.enter.prevent="runSelection"/>
          </div>
          <div class="pg-toolbar pg-execution">
            <label class="pg-inline">Execução
              <select v-model="mode" :disabled="busy"><option value="read">Somente leitura</option><option value="write">Gravação em transação</option><option value="maintenance">Manutenção (autocommit)</option></select>
            </label>
            <button class="button primary" :disabled="busy || !statement.trim()" @click="executeSql()">Executar</button>
            <label class="button pg-file-button" :class="{disabled: busy}"><Icon name="folder"/> Abrir arquivo SQL
              <input type="file" accept=".sql,text/plain" :disabled="busy" @change="loadSqlFile">
            </label>
          </div>
        </section>

        <section v-if="section === 'backup'">
          <h2>Backup e restauração</h2>
          <p v-if="!availability.transfer_available">Os utilitários PostgreSQL estão indisponíveis nesta instalação.</p>
          <template v-else>
            <p v-if="database">Base selecionada: <strong>{{ database }}</strong></p>
            <div class="pg-toolbar">
              <button class="button primary" :disabled="busy || !database" @click="downloadBackup"><Icon name="download"/> Baixar backup (.dump)</button>
              <button class="button" :disabled="busy || !cluster.sql_available" @click="restoreForm = {database: '', file: null}">
                <Icon name="import"/> Restaurar em nova base
              </button>
            </div>
            <p class="pg-meta">{{ cluster.sql_available ? 'Use um backup confiável de até 1 GiB.' : 'Configure o papel do editor SQL, com CREATEDB, para restaurar.' }}</p>
          </template>
        </section>

        <section v-if="section === 'dados' && grid">
          <div class="pg-toolbar pg-spread"><h2>{{ schema }}.{{ selected.name }}</h2>
            <div v-if="canEditRows" class="pg-toolbar"><button v-if="canOpenRowEditor" class="button primary" :disabled="busy" @click="openRow()">Novo registro</button>
              <button class="button" :disabled="busy" @click="sample('insert')">Montar INSERT</button>
              <button class="button" :disabled="busy" @click="sample('update')">Montar UPDATE</button>
              <button class="button" :disabled="busy" @click="sample('delete')">Montar DELETE</button></div>
          </div>
          <div class="pg-toolbar"><button class="button" :disabled="busy || dataPage <= 1" @click="browse(dataPage - 1)">Anterior</button>
            <span>Página {{ dataPage }}</span><button class="button" :disabled="busy || !grid.more" @click="browse(dataPage + 1)">Próxima</button>
          </div>
          <div v-if="canOpenRowEditor" class="pg-toolbar">
            <button class="button" :disabled="busy" @click="exportTable"><Icon name="download"/> Exportar tabela CSV</button>
            <label class="pg-inline">Importar CSV na tabela<input type="file" accept=".csv,text/csv" :disabled="busy" @change="importTable"></label>
          </div>
        </section>

        <section v-if="(section === 'sql' && result) || (section === 'dados' && grid)" class="pg-result">
          <div v-for="data in [section === 'sql' ? result : grid]" :key="section">
            <div class="pg-toolbar pg-spread"><p role="status">{{ data.command }}<span v-if="data.columns.length"> · {{ data.rows.length }} linha(s) exibida(s)</span><span v-if="data.truncated"> · resultado limitado</span></p>
              <button v-if="data.columns.length" class="button" @click="downloadGrid(data)"><Icon name="download"/> CSV</button></div>
            <div v-if="data.columns.length" class="table-scroll pg-grid">
              <table><thead><tr><th v-if="section === 'dados' && canEditExisting">Ações</th><th v-for="(column, index) in data.columns" :key="index">{{ column }}</th></tr></thead>
                <tbody><tr v-for="(row, index) in data.rows" :key="index">
                  <td v-if="section === 'dados' && canEditExisting"><div class="pg-toolbar">
                    <button class="icon-button" aria-label="Editar registro" title="Editar registro" :disabled="busy" @click="openRow(index)"><Icon name="edit"/></button>
                    <button class="icon-button" aria-label="Excluir registro" title="Excluir registro" :disabled="busy" @click="removeRow(index)"><Icon name="trash"/></button>
                  </div></td>
                  <td v-for="(cell, cellIndex) in row" :key="cellIndex" class="mono"><em v-if="cell === null">NULL</em><template v-else>{{ cell }}</template></td>
                </tr></tbody></table>
            </div>
          </div>
        </section>

        <section v-if="section === 'servidor' && server">
          <h2>Sessões</h2>
          <div class="table-scroll"><table><thead><tr><th>PID</th><th>Base</th><th>Usuário</th><th>Aplicação</th><th>Estado</th><th>Espera</th><th>Bloqueado por</th></tr></thead>
            <tbody><tr v-for="item in server.sessions" :key="item.pid"><td>{{ item.pid }}</td><td>{{ item.database }}</td><td>{{ item.username }}</td><td>{{ item.application }}</td>
              <td>{{ item.state || '—' }}</td><td>{{ item.wait_event || '—' }}</td><td>{{ item.blocked_by.join(', ') || '—' }}</td></tr></tbody></table></div>
          <h2>Papéis PostgreSQL</h2>
          <div class="table-scroll"><table><thead><tr><th>Nome</th><th>Login</th><th>Criar bases</th><th>Criar papéis</th><th>Superusuário</th></tr></thead>
            <tbody><tr v-for="item in server.roles" :key="item.name"><td>{{ item.name }}</td><td>{{ item.login ? 'Sim' : '—' }}</td>
              <td>{{ item.create_database ? 'Sim' : '—' }}</td><td>{{ item.create_role ? 'Sim' : '—' }}</td><td>{{ item.superuser ? 'Sim' : '—' }}</td></tr></tbody></table></div>
        </section>

        <section v-if="section === 'historico'">
          <h2>Alterações e manutenção</h2>
          <p v-if="!history.length">Nenhuma operação registrada.</p>
          <div v-else class="table-scroll"><table><thead><tr><th>Data</th><th>Operador</th><th>Login PostgreSQL</th><th>Base</th><th>Operação</th><th>Estado</th></tr></thead>
            <tbody><tr v-for="entry in history" :key="entry.id"><td>{{ entry.created_at }}</td><td>{{ entry.actor }}</td><td>{{ entry.details.postgres_role }}</td>
              <td>{{ entry.database }}</td><td>{{ entry.details.operation }}</td><td>{{ entry.action }}</td></tr></tbody></table></div>
        </section>
      </div>
    </section>

    <BaseModal v-if="catalogForm" :title="catalogForm.action === 'create' ? 'Novo schema' : 'Renomear ' + (catalogForm.resource === 'schema' ? 'schema' : 'objeto')"
      narrow @close="!busy && (catalogForm = null)">
      <form id="pg-catalog-form" @submit.prevent="submitCatalog">
        <label>Nome<input v-model="catalogForm.name" maxlength="63" required></label>
        <p v-if="error" class="message error" role="alert">{{ error }}</p>
      </form>
      <template #footer><button class="button" :disabled="busy" @click="catalogForm = null">Cancelar</button>
        <button class="button primary" form="pg-catalog-form" :disabled="busy || !catalogForm.name.trim()">Salvar</button></template>
    </BaseModal>

    <BaseModal v-if="restoreForm" title="Restaurar em nova base" narrow @close="!busy && (restoreForm = null)">
      <form id="pg-restore-form" @submit.prevent="restoreBackup">
        <label>Nome da nova base<input v-model="restoreForm.database" maxlength="63" required></label>
        <label>Backup (.dump)<input type="file" accept=".dump,.backup" required @change="restoreForm.file = $event.target.files[0]"></label>
        <p v-if="error" class="message error" role="alert">{{ error }}</p>
      </form>
      <template #footer><button class="button" :disabled="busy" @click="restoreForm = null">Cancelar</button>
        <button class="button primary" form="pg-restore-form" :disabled="busy || !restoreForm.file || !restoreForm.database.trim()">Restaurar</button></template>
    </BaseModal>
    <BaseModal v-if="actionForm" :title="actionForm.action === 'create' ? 'Criar base PostgreSQL' : 'Renomear base PostgreSQL'" narrow @close="!busy && (actionForm = null)">
      <form id="pg-database-action" @submit.prevent="submitDatabase">
        <label>Nome da base<input v-model="actionForm.name" maxlength="63" required autofocus></label>
        <p v-if="error" class="message error" role="alert">{{ error }}</p>
      </form>
      <template #footer><button class="button" :disabled="busy" @click="actionForm = null">Cancelar</button>
        <button class="button primary" form="pg-database-action" :disabled="busy || !actionForm.name.trim()">Salvar</button></template>
    </BaseModal>
    <BaseModal v-if="rowForm" :title="rowForm.action === 'insert' ? 'Novo registro' : 'Editar registro'" :subtitle="schema + '.' + selected.name" wide @close="!busy && (rowForm = null)">
      <form id="pg-row-form" class="pg-row-form" @submit.prevent="saveRow">
        <div v-for="field in rowForm.fields" :key="field.name">
          <label>{{ field.name }} · {{ field.type }}
            <textarea v-model="field.value" rows="2" :disabled="busy || field.useDefault || field.nullValue" maxlength="65536"/>
          </label>
          <div class="pg-toolbar">
            <label v-if="field.nullable" class="pg-inline"><input v-model="field.nullValue" type="checkbox" :disabled="busy || field.useDefault"> NULL</label>
            <label v-if="rowForm.action === 'insert'" class="pg-inline"><input v-model="field.useDefault" type="checkbox" :disabled="busy"> Usar padrão</label>
          </div>
        </div>
        <p v-if="error" class="message error" role="alert">{{ error }}</p>
      </form>
      <template #footer><button class="button" :disabled="busy" @click="rowForm = null">Cancelar</button>
        <button class="button primary" form="pg-row-form" :disabled="busy">Salvar registro</button></template>
    </BaseModal>
  </div>
</template>

<style scoped>
.pg-layout { display:grid; grid-template-columns:minmax(13rem, 17rem) minmax(0, 1fr); gap:1rem; align-items:start; }
.pg-catalog, .pg-content { min-width:0; padding:1rem; }
.pg-catalog { display:grid; gap:.75rem; }
.pg-toolbar, .pg-inline { display:flex; gap:.55rem; align-items:center; flex-wrap:wrap; }
.pg-toolbar h2 { margin:0; }
.pg-spread { justify-content:space-between; }
.pg-tabs { border-bottom:1px solid var(--line, #ddd); padding-bottom:.75rem; margin-bottom:1rem; }
.pg-tabs .button { min-height:2.15rem; }
.pg-meta { margin:.2rem 0; color:var(--muted, #555); font-size:.875rem; }
.pg-objects { max-height:55vh; overflow:auto; }
.pg-objects ul { list-style:none; margin:.2rem 0 .35rem .9rem; padding-left:.35rem; border-left:1px solid var(--line, #ddd); }
.pg-objects summary { cursor:pointer; padding:.4rem 0; color:var(--ink,#172338); }
.pg-objects summary span { margin-left:.25rem; font-weight:600; }
.pg-objects summary small { float:right; margin-right:.45rem; }
.pg-objects button { display:grid; gap:.15rem; width:100%; text-align:left; background:transparent;
  border:0; padding:.43rem; border-radius:.35rem; color:inherit; overflow-wrap:anywhere; }
.pg-objects button:hover,.pg-objects button[aria-pressed="true"] { background:#e9edf1; }
.pg-objects small { color:var(--muted, #555); }
.pg-code,.pg-editor { background:#f3f5f7; color:#172338; tab-size:2; }
.pg-code { max-height:18rem; overflow:auto; padding:.7rem; white-space:pre-wrap; overflow-wrap:anywhere; }
.pg-sql-workspace { display:grid; gap:.75rem; }
.pg-editor-area { display:grid; grid-template-columns:auto minmax(0, 1fr); border:1px solid var(--line,#ddd); border-radius:.5rem; overflow:hidden; }
.pg-editor-area:focus-within { outline:2px solid var(--primary,#235369); outline-offset:1px; }
.pg-editor, .pg-editor-gutter { font-size:.875rem; line-height:1.65; padding:.75rem; margin:0; border:0; border-radius:0; }
.pg-editor { width:100%; min-height:16rem; resize:vertical; outline:none; }
.pg-editor-gutter { min-width:3.5rem; text-align:right; height:0; min-height:100%; overflow:hidden; color:#546579; background:#e9edf1; user-select:none; }
.pg-execution { align-items:flex-end; }
.pg-file-button { position:relative; display:inline-flex; align-items:center; gap:.4rem; cursor:pointer; }
.pg-file-button input { opacity:0; position:absolute; inset:0; width:100%; padding:0; cursor:inherit; }
.pg-file-button:focus-within { outline:2px solid var(--primary,#235369); }
.pg-file-button.disabled { opacity:.55; cursor:default; }
.pg-query-tabs { margin:.5rem 0; }
.pg-query-tab { display:flex; align-items:center; gap:.15rem; }
.pg-result,.pg-definitions { margin-top:.75rem; }
.pg-result .pg-toolbar p { margin:.3rem 0; }
.pg-grid { max-height:36vh; }
.pg-grid td { white-space:pre-wrap; min-width:4rem; max-width:23rem; overflow-wrap:anywhere; }
.pg-definitions dt { font-weight:600; }
.pg-definitions dd { margin:.2rem 0 .65rem; overflow-wrap:anywhere; }
.pg-row-form { display:grid; gap:.75rem; }
@media (max-width:850px) { .pg-layout { grid-template-columns:minmax(0, 1fr); } .pg-objects { max-height:14rem; } }
</style>
