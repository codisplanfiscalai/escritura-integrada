<script setup>
import {computed,ref,watch} from 'vue';
import Icon from './Icon.vue';
import {api,can,scope,state} from '../lib/workspace';
const models=ref([]),assignments=ref([]),layouts=ref([]),family=ref(''),template=ref(null),date=ref(''),model=ref(''),templates=ref([]);
const signature=ref(''),layoutVersion=ref(''),delimiter=ref(';'),message=ref(''),busy=ref(false);
const query=ref(''), selected=ref(''), editor=ref('');
const referenceDate = new Date().toLocaleDateString('sv-SE');
const active = computed(() => assignments.value.find(item => item.start_date <= referenceDate));
const keyOf = (group, name, version) => JSON.stringify([group,name,version]);
const catalog = computed(() => [
  ...models.value.map(model => ({
    item:model, group:'model', key:keyOf('model',model.family,model.revision), name:model.family,
    version:model.revision, badge:active.value?.family===model.family && active.value?.revision===model.revision ? 'Vigente' : 'Publicada',
    description:model.model ? 'Documento ' + model.model : 'Todos os documentos',
  })),
  ...layouts.value.map(layout => ({
    item:layout, group:'layout', key:keyOf('layout',layout.signature,layout.version), name:layout.signature,
    version:layout.version, badge:'Cadastrado', description:'Leiaute TXT',
  })),
]);
const visible = computed(() => {
  const text = query.value.trim().toLocaleLowerCase('pt-BR');
  return catalog.value.filter(row => [row.name,row.version,row.badge,row.description].join(' ').toLocaleLowerCase('pt-BR').includes(text));
});
const entry = computed(() => catalog.value.find(row => row.key===selected.value));
const layoutColumns = computed(() => {
  if (entry.value?.group!=='layout') return {};
  try { return JSON.parse(entry.value.item.columns_json || '{}'); }
  catch { return {}; }
});
function select(row) {
  selected.value=row.key;
  editor.value='';
}
const fields={direction:'Direção',model:'Modelo',number:'Número',series:'Série',issue_date:'Data de emissão',partner_name:'Participante',partner_tax_id:'CPF/CNPJ do participante',cfop:'CFOP',total:'Total'};
const columns=ref(Object.fromEntries(Object.keys(fields).map(k=>[k,k])));
let sequence=0;
async function refresh(){
 const rev=++sequence;models.value=[];assignments.value=[];layouts.value=[];templates.value=[];message.value='';template.value=null;selected.value='';editor.value='';
 if(!state.companyId)return;
 try{const data=await api(scope('/assisted/parameters'));
 if(rev!==sequence)return;models.value=data.models;assignments.value=data.assignments;layouts.value=data.layouts;
 const initial=catalog.value.find(row=>row.badge==='Vigente') || catalog.value[0];
 if(initial)select(initial);
 const bases=await api('/templates');if(rev===sequence)templates.value=bases.filter(t=>t.source_company_id===state.companyId);
 }catch(e){if(rev===sequence)message.value=e.message}
}
watch(()=>state.companyId,()=>{query.value='';refresh();},{immediate:true});
async function save(kind,payload){const rev=sequence;busy.value=true;
 try{await api(scope('/assisted/parameters/'+kind),{method:'POST',body:payload});if(rev===sequence){await refresh();message.value='Cadastro salvo.'}}
 catch(e){if(rev===sequence)message.value=e.message}finally{busy.value=false}}
</script>
<template>
  <section class="rtc-workbench-head rtc-panel-heading">
    <div><h2>Modelos e leiautes de recepção</h2><p class="rtc-note">Versões publicadas, vigências da empresa e formatos de importação.</p></div>
    <div class="rtc-inline-actions">
      <button v-if="state.session?.user?.role==='admin'" class="button small" type="button" @click="editor='publish'">Publicar versão global</button>
      <button v-if="can('fiscal.parameters','edit')" class="button small" type="button" @click="editor='layout'"><Icon name="plus" :size="14"/> Novo leiaute TXT</button>
    </div>
  </section>
  <p v-if="message" class="message subtle" role="status">{{message}}</p>
  <div class="rtc-workbench rtc-models">
    <section class="panel rtc-queue">
      <header class="rtc-block-heading"><h3>Catálogo de versões</h3><label class="rtc-catalog-search">Pesquisar<input v-model="query" type="search" placeholder="Nome, versão ou situação"></label></header>
      <p v-if="!visible.length" class="rtc-empty">Nenhuma versão encontrada.</p>
      <ul class="rtc-picker">
        <li v-for="row in visible" :key="row.key">
          <button type="button" :aria-current="entry?.key===row.key && !editor ? 'true' : undefined" @click="select(row)">
            <strong>{{row.name}} · v{{row.version}}</strong>
            <span class="badge rtc-status" :data-tone="row.badge==='Vigente' ? 'matching' : 'neutral'">{{row.badge}}</span>
            <small>{{row.description}}</small>
          </button>
        </li>
      </ul>
    </section>

    <section class="panel rtc-workbench-detail">
      <template v-if="editor==='publish'">
        <div class="rtc-panel-heading"><h3>Publicar versão global</h3><button type="button" class="text-button" @click="editor=''">Voltar à prévia</button></div>
        <fieldset class="rtc-editor-form" :disabled="busy">
          <label>Família do modelo <input v-model="family"></label>
          <label>Modelo tributário de origem <select v-model="template"><option v-for="t in templates" :key="t.id" :value="t.id">{{t.name}}</option></select></label>
          <label>Documento <select v-model="model"><option value="">Todos</option><option v-for="m in ['55','65','57','62','66','NFSE']" :key="m">{{m}}</option></select></label>
          <label>Vigência <input type="date" v-model="date"></label>
          <button class="button primary" type="button" :disabled="!family||!template||!date" @click="save('models',{family,template_id:template,start_date:date,model})">Publicar versão</button>
        </fieldset>
      </template>
      <template v-else-if="editor==='layout'">
        <div class="rtc-panel-heading"><h3>Novo leiaute delimitado</h3><button type="button" class="text-button" @click="editor=''">Voltar à prévia</button></div>
        <fieldset class="rtc-editor-form" :disabled="busy||!can('fiscal.parameters','edit')">
          <label>Identificador <input v-model="signature"></label>
          <label>Versão <input v-model="layoutVersion"></label>
          <label>Separador <select v-model="delimiter"><option>;</option><option>,</option><option>|</option></select></label>
          <p class="rtc-note">Cabeçalho: ESCRITURA|identificador|versão|CNPJ. Informe os nomes das colunas na segunda linha.</p>
          <div class="rtc-mapping"><label v-for="(label,k) in fields" :key="k">{{label}} <input v-model="columns[k]"></label></div>
          <button class="button primary" type="button" @click="save('layouts',{signature,version:layoutVersion,delimiter,columns})">Cadastrar versão</button>
        </fieldset>
      </template>
      <template v-else-if="entry">
        <div class="rtc-panel-heading">
          <div><h3>{{entry.name}} · v{{entry.version}}</h3><p class="rtc-note">{{entry.description}}</p></div>
          <span class="badge rtc-status" :data-tone="entry.badge==='Vigente' ? 'matching' : 'neutral'">{{entry.badge}}</span>
        </div>
        <template v-if="entry.group==='model'">
          <dl class="rtc-flow-values">
            <div><dt>Publicada com vigência a partir de</dt><dd>{{entry.item.start_date}}</dd></div>
            <div v-if="entry.badge==='Vigente'"><dt>Vigência na empresa</dt><dd>{{active.start_date}}</dd></div>
          </dl>
          <fieldset class="rtc-editor-form rtc-detail-section" :disabled="busy||!can('fiscal.parameters','edit')">
            <legend>Aplicação na empresa</legend>
            <label>Início da vigência <input v-model="date" type="date"></label>
            <button class="button primary" type="button" :disabled="!date" @click="save('assignments',{family:entry.item.family,revision:entry.item.revision,start_date:date})">Aplicar à empresa</button>
          </fieldset>
        </template>
        <template v-else>
          <dl class="rtc-flow-values"><div><dt>Separador</dt><dd><code>{{entry.item.delimiter}}</code></dd></div></dl>
          <section class="rtc-detail-section"><h3>Colunas cadastradas</h3>
            <dl class="rtc-mapping rtc-mapping-preview">
              <div v-for="(column, key) in layoutColumns" :key="key"><dt>{{fields[key] || key}}</dt><dd>{{column}}</dd></div>
            </dl>
          </section>
        </template>
      </template>
      <section v-else class="rtc-detail-empty">
        <Icon name="file" :size="24"/><h3>Prévia da versão</h3><p class="rtc-note">Selecione um modelo ou leiaute do catálogo.</p>
      </section>

      <section v-if="!editor && assignments.length" class="rtc-detail-section">
        <h3>Histórico de vigências</h3>
        <ul class="rtc-assignment-list">
          <li v-for="a in assignments" :key="a.start_date">
            <span>{{a.family}} · v{{a.revision}}</span><time :datetime="a.start_date">{{a.start_date}}</time>
            <span v-if="a.start_date===active?.start_date" class="badge rtc-status" data-tone="matching">Vigente</span>
          </li>
        </ul>
      </section>
    </section>
  </div>
</template>
