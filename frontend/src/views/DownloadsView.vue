<script setup>
import { computed, onActivated, ref } from 'vue';
import Icon from '../components/Icon.vue';
import SectionTabs from '../components/SectionTabs.vue';
import { api, ask, state } from '../lib/workspace';
import { dateTime } from '../lib/format';

const tab = ref('files'), files = ref([]), bundled = ref([]), audit = ref(null);
const loading = ref(false), error = ref('');
const admin = computed(() => state.session?.user?.role === 'admin' && !state.session?.demo);
const tabs = [{id:'files',label:'Instaladores'},{id:'audit',label:'Armazenamento e histórico'}];
const origin = window.location.origin;
const products = {monitor:'Escriture Monitor',escritura:'Escritura Integrada'};
const platforms = {'windows-x64':'Windows 64 bits','windows-x86':'Windows 32 bits','macos-arm64':'macOS Apple Silicon',
  'macos-x64':'macOS Intel','linux-amd64':'Linux amd64'};
const number = new Intl.NumberFormat('pt-BR', {maximumFractionDigits:1});
function size(n) {
  if (n < 1024) return number.format(n) + ' B';
  if (n < 1024**2) return number.format(n/1024) + ' KiB';
  if (n < 1024**3) return number.format(n/1024**2) + ' MiB';
  return number.format(n/1024**3) + ' GiB';
}
let revision = 0;
async function refresh(clean=false) {
  const id=++revision;
  loading.value=true; error.value='';
  try {
    if (tab.value==='audit' && admin.value) {
      const result=await api('/downloads/retention',clean ? {method:'POST'} : {});
      if(id===revision) audit.value=result;
    } else {
      const result=await api('/downloads');
      if(id===revision) { files.value=result.files; bundled.value=result.bundled; }
    }
  } catch(e) { if(id===revision) error.value=e.message; }
  finally { if(id===revision) loading.value=false; }
}
function changeTab(value) { tab.value=value; refresh(); }
async function cleanup() {
  if(!await ask({title:'Remover instaladores excedentes?',message:'O inventário será conferido novamente. A limpeza alcança somente os instaladores de distribuição identificados no MinIO.',confirmLabel:'Aplicar retenção',danger:true})) return;
  await refresh(true);
}
onActivated(()=>refresh());
</script>

<template>
  <div class="view">
    <header class="view-heading"><div><h1>Downloads</h1><p>Instaladores por plataforma e versão.</p></div>
      <button class="button" :disabled="loading" @click="refresh()"><Icon name="refresh" :size="15"/>Atualizar</button>
    </header>
    <SectionTabs v-if="admin" id="downloads" label="Downloads" :model-value="tab" :tabs="tabs" @update:model-value="changeTab"/>
    <p v-if="loading" role="status">Consultando downloads…</p>
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <div :id="'downloads-panel-'+tab" :role="admin ? 'tabpanel' : undefined" :aria-labelledby="admin ? 'downloads-tab-'+tab : undefined">
      <template v-if="tab==='files'">
        <p v-if="!loading && !error && !files.length" class="message info">Esta instalação ainda não contém pacotes de download.</p>
        <template v-for="(name,product) in products" :key="product">
          <section v-if="files.some(f=>f.product===product)" class="panel panel-body downloads"><h2>{{ name }}</h2>
            <div class="table-scroll"><table><thead><tr><th>Plataforma</th><th>Versão</th><th>Tamanho</th><th>Instalador</th></tr></thead>
              <tbody><tr v-for="file in files.filter(f=>f.product===product)" :key="file.name">
                <td>{{ platforms[file.platform] }}</td><td>{{ file.version }} <small>{{ bundled.includes(file.name) ? 'Atual' : 'Anterior' }}</small></td><td>{{ size(file.size) }}</td>
                <td><a class="button" :href="file.product==='monitor' ? '/api/downloads/monitor/package/'+encodeURIComponent(file.platform)+'?origin='+encodeURIComponent(origin)+'&sha256='+file.sha256 : '/api/downloads/'+encodeURIComponent(file.name)+'?sha256='+file.sha256" :title="'SHA-256 '+file.sha256" download>
                  <Icon name="download"/> {{ file.product==='monitor' ? 'Baixar Monitor para esta instalação' : file.name.endsWith('.zip') ? 'Baixar ZIP portátil' : 'Baixar instalador' }}</a></td>
              </tr></tbody></table></div>
          </section>
        </template>
      </template>
      <template v-else-if="admin && audit">
        <section v-if="audit.configured" class="panel panel-body downloads">
          <div class="inventory-heading"><h2>Instaladores no MinIO</h2>
            <button class="button" :disabled="loading || !!error || !audit.ready || !audit.removable" @click="cleanup"><Icon name="trash" :size="15"/>Aplicar retenção</button></div>
          <p>{{ size(audit.bytes) }} em instaladores reconhecidos · {{ size(audit.removable_bytes) }} em {{ audit.removable }} cópia(s) excedente(s).</p>
          <p v-if="!audit.ready" class="message info">A limpeza aguarda a publicação completa da versão mais recente do Monitor.</p>
          <div v-if="audit.groups.length" class="table-scroll"><table><thead><tr><th>Produto</th><th>Versão</th><th>Cópias armazenadas</th><th>Espaço ocupado</th><th>Para remover</th></tr></thead>
            <tbody><tr v-for="row in audit.groups" :key="row.product+row.version"><td>{{ products[row.product] || row.product }}</td><td>{{ row.version }}</td>
              <td>{{ row.files }}</td><td>{{ size(row.size) }}</td><td>{{ size(row.removable_bytes) }}</td></tr></tbody>
          </table></div>
        </section>
        <p v-else class="message info">Esta instalação serve os arquivos empacotados localmente. O MinIO está desativado.</p>
        <section class="panel panel-body downloads"><h2>Histórico de limpeza</h2>
          <p v-if="!audit.history.length">Nenhuma limpeza registrada.</p>
          <div v-else class="table-scroll"><table><thead><tr><th>Data</th><th>Responsável</th><th>Versões</th><th>Cópias removidas</th><th>Espaço liberado</th><th>Situação</th></tr></thead>
            <tbody><tr v-for="row in audit.history" :key="row.date+row.actor"><td>{{ dateTime(row.date) }}</td><td>{{ row.actor }}</td><td>{{ row.versions.join(', ') }}</td>
              <td>{{ row.removed }}</td><td>{{ size(row.bytes) }}</td><td>{{ row.complete ? 'Concluída' : 'Parcial' }}</td></tr></tbody></table></div>
        </section>
      </template>
    </div>
  </div>
</template>
<style scoped>
.downloads { margin-bottom:12px; }
.downloads h2 { margin:0; }
.downloads p,.downloads .table-scroll { margin-top:12px; }
.downloads a { text-decoration:none; }
.downloads td small { display:inline-block;margin-left:4px;color:var(--muted); }
.inventory-heading { display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap; }
</style>
