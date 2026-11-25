<script setup>
import { computed, onMounted, ref } from 'vue';
import Icon from '../components/Icon.vue';
import { api, ask, notify } from '../lib/workspace';

const catalog=ref(null), selected=ref(null), browse=ref(null), result=ref(null), integrity=ref(null);
const filter=ref(''), section=ref('structure'), offset=ref(0), statement=ref('SELECT name, type FROM sqlite_schema ORDER BY type, name;');
const previousPages=ref([]);
const writing=ref(false), busy=ref(false), error=ref('');
const sections=[['structure','Estrutura'],['data','Dados'],['sql','SQL'],['maintenance','Manutenção']];
const objects=computed(() => (catalog.value?.objects || []).filter(item => item.name.toLowerCase().includes(filter.value.trim().toLowerCase())));
const get=(path,options)=>api('/sqlite-manager/'+path,options);
const query=(path,params)=>path+'?'+new URLSearchParams(params);
const formattedSize=bytes=>new Intl.NumberFormat('pt-BR',{maximumFractionDigits:1}).format(bytes/(1024**2))+' MiB';
async function run(callback) {
  if (busy.value) return;
  busy.value=true; error.value='';
  try { await callback(); }
  catch (fault) { error.value=fault.message; }
  finally { busy.value=false; }
}
async function refresh() { await run(async()=>{catalog.value=await get('catalog');}); }
async function select(name) {
  await run(async()=>{
    selected.value=await get(query('object',{name}));
    section.value='structure';
    browse.value=null;
    offset.value=0;
    previousPages.value=[];
  });
}
async function readData(next, direction) {
  if (!selected.value) return;
  await run(async()=>{
    browse.value=await get(query('data',{name:selected.value.name,offset:next}));
    if (direction==='next') previousPages.value.push(offset.value);
    else if (direction==='previous') previousPages.value.pop();
    else previousPages.value=[];
    offset.value=next;
  });
}
function switchSection(value) {
  section.value=value;
  error.value='';
  if (value==='data' && !browse.value) readData(0);
}
async function execute() {
  if (!statement.value.trim() || busy.value) return;
  const write=writing.value;
  let confirmation='';
  if (write) {
    confirmation=await ask({title:'Executar alteração no SQLite?',message:'Digite '+catalog.value.filename+' para confirmar.',
      inputLabel:'Nome do banco',required:true,confirmLabel:'Executar alteração',danger:true});
    if (!confirmation) return;
  }
  await run(async()=>{
    result.value=null;
    result.value=await get('query',{method:'POST',body:{sql:statement.value,write,confirmation}});
    if (write) { browse.value=null; notify('Alteração executada.'); }
  });
}
async function verify() { await run(async()=>{integrity.value=(await get('integrity')).messages;}); }
onMounted(refresh);
</script>

<template>
  <div class="view">
    <header class="view-heading">
      <div><h1>Administração SQLite</h1><p v-if="catalog">{{catalog.filename}} · SQLite {{catalog.version}} · {{formattedSize(catalog.bytes)}}</p></div>
      <button class="button" :disabled="busy" @click="refresh"><Icon name="refresh"/> Atualizar</button>
    </header>
    <p v-if="error" class="message error" role="alert">{{error}}</p>
    <div v-if="catalog" class="sqlite-layout">
      <aside class="panel panel-body">
        <h2>Catálogo</h2>
        <label>Buscar tabelas e visões<input v-model="filter" type="search" placeholder="Nome do objeto"></label>
        <ul class="sqlite-objects">
          <li v-for="item in objects" :key="item.name">
            <button type="button" :class="{active:item.name===selected?.name}" :disabled="busy" @click="select(item.name)">
              <strong>{{item.name}}</strong><small>{{item.type==='table'?'Tabela':'Visão'}}</small>
            </button>
          </li>
        </ul>
      </aside>
      <section class="panel panel-body sqlite-workspace">
        <nav class="sqlite-nav" aria-label="Administração SQLite">
          <button v-for="[id,label] in sections" :key="id" :class="{active:section===id}"
            :aria-current="section===id?'page':undefined" :disabled="busy || (id==='data' && !selected)"
            @click="switchSection(id)">{{label}}</button>
        </nav>
        <p v-if="busy" class="muted" role="status">Processando…</p>
        <template v-if="section==='structure'">
          <template v-if="selected">
            <h2>{{selected.name}}</h2>
            <div class="table-scroll"><table>
              <thead><tr><th>Coluna</th><th>Tipo</th><th>Obrigatória</th><th>Chave primária</th></tr></thead>
              <tbody><tr v-for="column in selected.columns" :key="column.name"><td>{{column.name}}</td>
                <td>{{column.type || '–'}}</td><td>{{column.required?'Sim':'–'}}</td><td>{{column.pk?'Sim':'–'}}</td></tr></tbody>
            </table></div>
            <p v-if="selected.indexes.length">Índices: {{selected.indexes.map(item=>item.name).join(', ')}}</p>
            <pre v-if="selected.sql" class="sqlite-definition">{{selected.sql}}</pre>
          </template>
          <p v-else>Selecione uma tabela ou visão para conferir a estrutura.</p>
        </template>
        <template v-if="section==='data' && browse">
          <div class="view-heading"><h2>{{selected.name}}</h2>
            <div class="sqlite-actions">
              <button class="button small" :disabled="busy || !previousPages.length"
                @click="readData(previousPages.at(-1), 'previous')">Anterior</button>
              <button class="button small" :disabled="busy || !browse.more || !browse.rows.length"
                @click="readData(offset+browse.rows.length, 'next')">Próxima</button>
            </div>
          </div>
        </template>
        <template v-if="section==='sql'">
          <label>Instrução SQL<textarea v-model="statement" rows="7" class="mono" maxlength="64000"
            @keydown.ctrl.enter.prevent="execute" @keydown.meta.enter.prevent="execute"></textarea></label>
          <div class="sqlite-actions">
            <label><input type="checkbox" v-model="writing"> Permitir alterações em dados</label>
            <button class="button primary" :disabled="busy || !statement.trim()" @click="execute">Executar</button>
          </div>
          <p v-if="result?.affected != null">{{result.affected}} registro(s) afetado(s).</p>
          <p v-if="result?.more">O resultado exibido foi limitado.</p>
        </template>
        <div v-if="(section==='data' && browse?.columns.length) || (section==='sql' && result?.columns.length)" class="table-scroll">
          <table>
            <thead><tr><th v-for="(column,index) in (section==='data'?browse:result).columns" :key="index">{{column}}</th></tr></thead>
            <tbody><tr v-for="(row,rowIndex) in (section==='data'?browse:result).rows" :key="rowIndex">
              <td v-for="(value,index) in row" :key="index" :class="{muted:value===null}">{{value ?? 'NULL'}}</td>
            </tr></tbody>
          </table>
        </div>
        <template v-if="section==='maintenance'">
          <h2>Integridade e backup</h2>
          <div class="sqlite-actions">
            <button class="button" :disabled="busy" @click="verify">Verificar integridade</button>
            <a class="button primary" href="/api/sqlite-manager/backup" download><Icon name="download"/> Baixar backup SQLite</a>
          </div>
          <div v-if="integrity"><p v-for="(message,index) in integrity" :key="index">{{message==='ok'?'Integridade verificada.':message}}</p></div>
        </template>
      </section>
    </div>
  </div>
</template>

<style scoped>
.sqlite-layout{display:grid;grid-template-columns:minmax(14rem,19rem) minmax(0,1fr);gap:1rem;align-items:start}
.sqlite-layout h2{margin:0 0 .65rem}
.sqlite-objects{list-style:none;margin:.6rem 0 0;padding:0;max-height:61vh;overflow:auto}
.sqlite-objects button{display:flex;flex-direction:column;text-align:left;width:100%;overflow-wrap:anywhere;border:0;
  border-radius:.3rem;background:transparent;color:inherit;padding:.55rem;cursor:pointer}
.sqlite-objects button.active,.sqlite-objects button:hover{background:#e7f0f3}
.sqlite-objects small{color:var(--muted,#557084)}
.sqlite-nav{display:flex;flex-wrap:wrap;gap:.5rem;border-bottom:1px solid var(--line,#dee6ea);margin-bottom:1rem}
.sqlite-nav button{border:0;border-bottom:2px solid transparent;background:none;color:inherit;padding:.55rem .8rem;cursor:pointer}
.sqlite-nav button.active{border-color:#16485b;color:#16485b;font-weight:650}
.sqlite-nav button:disabled{opacity:.55;cursor:default}
.sqlite-actions{display:flex;gap:.65rem;align-items:center;flex-wrap:wrap;margin:.7rem 0}
.sqlite-definition{overflow:auto;background:#f1f5f7;padding:.8rem;white-space:pre-wrap}
.sqlite-workspace textarea{width:100%}
@media(max-width:850px){.sqlite-layout{grid-template-columns:1fr}.sqlite-objects{max-height:12rem}}
</style>
