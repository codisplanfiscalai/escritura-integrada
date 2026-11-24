<script setup>
import {ref,watch} from 'vue';
import {api,can,scope,state} from '../lib/workspace';
const models=ref([]),assignments=ref([]),layouts=ref([]),family=ref(''),revision=ref(null),template=ref(null),date=ref(''),model=ref(''),templates=ref([]);
const signature=ref(''),layoutVersion=ref(''),delimiter=ref(';'),message=ref(''),busy=ref(false);
const fields={direction:'Direção',model:'Modelo',number:'Número',series:'Série',issue_date:'Data de emissão',partner_name:'Participante',partner_tax_id:'CPF/CNPJ do participante',cfop:'CFOP',total:'Total'};
const columns=ref(Object.fromEntries(Object.keys(fields).map(k=>[k,k])));
let sequence=0;
async function refresh(){
 const rev=++sequence;models.value=[];assignments.value=[];layouts.value=[];templates.value=[];message.value='';template.value=revision.value=null;
 if(!state.companyId)return;
 try{const data=await api(scope('/assisted/parameters'));
 if(rev!==sequence)return;models.value=data.models;assignments.value=data.assignments;layouts.value=data.layouts;
 const bases=await api('/templates');if(rev===sequence)templates.value=bases.filter(t=>t.source_company_id===state.companyId);
 }catch(e){if(rev===sequence)message.value=e.message}
}
watch(()=>state.companyId,refresh,{immediate:true});
async function save(kind,payload){const rev=sequence;busy.value=true;
 try{await api(scope('/assisted/parameters/'+kind),{method:'POST',body:payload});if(rev===sequence){await refresh();message.value='Cadastro salvo.'}}
 catch(e){if(rev===sequence)message.value=e.message}finally{busy.value=false}}
</script>
<template><section class="panel"><h2>Modelos e leiautes de recepção</h2><p role="status">{{message}}</p>
<fieldset :disabled="busy||!can('fiscal.parameters','edit')"><legend>Modelo da empresa</legend>
<label>Modelo e versão <select v-model="revision"><option v-for="m in models" :value="m" :key="m.family+m.revision">{{m.family}} · v{{m.revision}} · {{m.model||'Todos os documentos'}}</option></select></label>
<label>Início da vigência <input v-model="date" type="date"></label>
<button class="button" :disabled="!revision||!date" @click="save('assignments',{family:revision.family,revision:revision.revision,start_date:date})">Aplicar à empresa</button>
<ul><li v-for="a in assignments" :key="a.start_date">{{a.start_date}} · {{a.family}} v{{a.revision}}</li></ul></fieldset>
<details v-if="state.session?.user?.role==='admin'"><summary>Publicar versão global</summary><label>Família do modelo <input v-model="family"></label><label>Modelo tributário de origem <select v-model="template"><option v-for="t in templates" :key="t.id" :value="t.id">{{t.name}}</option></select></label><label>Documento <select v-model="model"><option value="">Todos</option><option v-for="m in ['55','65','57','62','66','NFSE']" :key="m">{{m}}</option></select></label><label>Vigência <input type="date" v-model="date"></label><button class="button" :disabled="busy||!family||!template||!date" @click="save('models',{family,template_id:template,start_date:date,model})">Publicar versão</button></details>
<details><summary>Leiautes TXT desta empresa</summary><p v-for="l in layouts" :key="l.signature+l.version">{{l.signature}} · {{l.version}}</p><fieldset :disabled="busy||!can('fiscal.parameters','edit')"><legend>Novo leiaute delimitado</legend><label>Identificador <input v-model="signature"></label><label>Versão <input v-model="layoutVersion"></label><label>Separador <select v-model="delimiter"><option>;</option><option>,</option><option>|</option></select></label><p>Cabeçalho de identificação: ESCRITURA|identificador|versão|CNPJ. Na segunda linha, informe os nomes das colunas.</p><label v-for="(label,k) in fields" :key="k">{{label}} <input v-model="columns[k]"></label><button class="button" @click="save('layouts',{signature,version:layoutVersion,delimiter,columns})">Cadastrar versão</button></fieldset></details></section></template>
