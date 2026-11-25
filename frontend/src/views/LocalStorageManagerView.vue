<script setup>
import { computed,onMounted,ref } from 'vue';
import Icon from '../components/Icon.vue';
import BaseModal from '../components/BaseModal.vue';
import { api,ask,notify,state } from '../lib/workspace';

const mode=ref('documents'), files=ref([]), documents=ref([]), filter=ref({company_id:'',year:'',category:''});
const offset=ref(0), more=ref(false), path=ref(''), newFolder=ref(null), busy=ref(false), error=ref('');
const categories={originals:'Originais',auxiliary:'Auxiliares',audit:'Auditoria',reports:'Relatórios'};
const number=new Intl.NumberFormat('pt-BR');
const address=(entry,params={})=>'/local-storage-manager/'+entry+'?'+new URLSearchParams(params);
const download=(entry,params)=>'/api'+address(entry,params);
const at=name=>[path.value,name].filter(Boolean).join('/');
const parent=computed(()=>path.value.split('/').slice(0,-1).join('/'));
async function run(callback) {
  if (busy.value) return;
  busy.value=true;error.value='';
  try { await callback(); }
  catch (fault) { error.value=fault.message; }
  finally { busy.value=false; }
}
async function listDocuments(next=0) {
  const filters=Object.fromEntries(Object.entries(filter.value).filter(([,value])=>value));
  const data=await api(address('documents',{...filters,offset:next}));
  documents.value=data.items;more.value=data.more;offset.value=next;
}
async function listFiles(next=path.value) {
  const data=await api(address('files',{path:next}));
  path.value=data.path;files.value=data.items;
}
function select(value) {
  mode.value=value;
  run(value==='files'?listFiles:listDocuments);
}
async function createFolder() {
  await run(async()=>{
    await api(address('folder'),{method:'POST',body:{path:path.value,name:newFolder.value.trim()}});
    newFolder.value=null;
    await listFiles();
    notify('Pasta criada.');
  });
}
async function upload(event) {
  const file=event.target.files[0];event.target.value='';
  if (!file) return;
  await run(async()=>{
    const body=new FormData();body.set('file',file);body.set('path',path.value);
    await api(address('file'),{method:'POST',body});
    await listFiles();
    notify('Arquivo enviado.');
  });
}
async function remove(entry) {
  if (!await ask({title:'Excluir '+entry.name+'?',message:'Pastas precisam estar vazias.',confirmLabel:'Excluir',danger:true})) return;
  await run(async()=>{
    await api(address('file',{path:at(entry.name)}),{method:'DELETE'});
    await listFiles();
    notify('Entrada excluída.');
  });
}
onMounted(()=>run(listDocuments));
</script>

<template>
  <div class="view">
    <header class="view-heading"><div><h1>Armazenamento local</h1><p>Arquivos do Escritura</p></div>
      <button class="button" :disabled="busy" @click="mode==='documents'?run(()=>listDocuments(offset)):run(listFiles)">
        <Icon name="refresh"/> Atualizar
      </button>
    </header>
    <nav class="local-nav" aria-label="Armazenamento local">
      <button class="button" :class="{primary:mode==='documents'}" :disabled="busy" @click="select('documents')">Arquivos das empresas</button>
      <button class="button" :class="{primary:mode==='files'}" :disabled="busy" @click="select('files')">Pasta administrativa</button>
    </nav>
    <p v-if="error && newFolder===null" role="alert" class="message error">{{error}}</p>
    <p v-if="busy" role="status" class="muted">Processando…</p>
    <section v-if="mode==='documents'" class="panel">
      <form class="panel-body local-filters" @submit.prevent="run(()=>listDocuments())">
        <label>Empresa<select v-model="filter.company_id"><option value="">Todas</option>
          <option v-for="company in state.companies" :key="company.id" :value="company.id">{{company.name}}</option>
        </select></label>
        <label>Exercício<input type="number" min="1900" max="2199" v-model="filter.year"></label>
        <label>Categoria<select v-model="filter.category"><option value="">Todas</option>
          <option v-for="(label,key) in categories" :key="key" :value="key">{{label}}</option>
        </select></label>
        <button class="button" :disabled="busy" type="submit">Filtrar</button>
      </form>
      <div class="table-scroll"><table>
        <thead><tr><th>Arquivo</th><th>Empresa</th><th>Exercício</th><th>Categoria</th><th>Tamanho</th><th>Ação</th></tr></thead>
        <tbody><tr v-for="item in documents" :key="item.id">
          <td>{{item.filename}}</td><td>{{item.company}}</td><td>{{item.year}}</td><td>{{categories[item.category]}}</td>
          <td>{{number.format(item.bytes)}} B</td><td><a class="button small" :href="download('document',{company_id:item.company_id,id:item.id})" download>Baixar</a></td>
        </tr><tr v-if="!busy && !documents.length"><td colspan="6">Nenhum arquivo encontrado.</td></tr></tbody>
      </table></div>
      <div class="panel-body local-nav">
        <button class="button small" :disabled="busy || !offset" @click="run(()=>listDocuments(offset-50))">Anterior</button>
        <button class="button small" :disabled="busy || !more" @click="run(()=>listDocuments(offset+50))">Próxima</button>
      </div>
    </section>
    <section v-else class="panel">
      <div class="panel-body local-filters">
        <button v-if="path" class="button" :disabled="busy" @click="run(()=>listFiles(parent))">Pasta anterior</button>
        <h2>{{path || 'Pasta administrativa'}}</h2>
        <button class="button" :disabled="busy" @click="error='';newFolder=''"><Icon name="folder"/> Nova pasta</button>
        <label class="local-upload">Enviar arquivo<input type="file" :disabled="busy" @change="upload"></label>
      </div>
      <div class="table-scroll"><table>
        <thead><tr><th>Nome</th><th>Tamanho</th><th>Ações</th></tr></thead>
        <tbody><tr v-for="entry in files" :key="entry.name">
          <td><button v-if="entry.directory" type="button" class="button small" :disabled="busy" @click="run(()=>listFiles(at(entry.name)))">
            <Icon name="folder"/> {{entry.name}}</button><span v-else>{{entry.name}}</span></td>
          <td>{{entry.directory?'–':number.format(entry.bytes)+' B'}}</td>
          <td><div class="local-nav"><a v-if="!entry.directory" class="button small" :href="download('file',{path:at(entry.name)})" download>Baixar</a>
            <button class="button small" type="button" :disabled="busy" @click="remove(entry)">Excluir</button></div></td>
        </tr><tr v-if="!busy && !files.length"><td colspan="3">A pasta está vazia.</td></tr></tbody>
      </table></div>
    </section>
    <BaseModal v-if="newFolder!==null" title="Nova pasta" @close="newFolder=null">
      <p v-if="error" class="message error" role="alert">{{error}}</p>
      <form id="local-folder" @submit.prevent="createFolder"><label>Nome<input autofocus required v-model="newFolder"></label></form>
      <template #footer><button class="button" @click="newFolder=null">Cancelar</button>
        <button type="submit" form="local-folder" class="button primary" :disabled="busy || !newFolder.trim()">Criar</button></template>
    </BaseModal>
  </div>
</template>

<style scoped>
.local-nav,.local-filters{display:flex;align-items:end;flex-wrap:wrap;gap:.65rem}
.local-nav{margin-bottom:.8rem}
td .local-nav,.panel-body.local-nav{margin-bottom:0}
.local-filters label{flex:1;min-width:10rem}
.local-filters h2{font-size:1.08rem;margin:0 auto 0 0;overflow-wrap:anywhere}
.local-upload{max-width:18rem}
</style>
