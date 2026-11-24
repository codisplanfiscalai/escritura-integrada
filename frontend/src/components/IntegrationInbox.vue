<script setup>
import {ref,watch} from 'vue';
import {api,can,scope,state,navigate} from '../lib/workspace';
const props=defineProps({env:String,period:String});
const batches=ref([]),detail=ref(null),selected=ref([]),message=ref(''),offset=ref(0),busy=ref(false);
let generation=0;
async function refresh(){
 const rev=++generation; detail.value=null;selected.value=[];message.value='';batches.value=[];
 try{const data=await api(scope('/assisted/inbox?'+new URLSearchParams({env:props.env,offset:offset.value})));if(rev===generation)batches.value=data;}catch(e){if(rev===generation)message.value=e.message}
}
watch(()=>[state.companyId,props.env,props.period],()=>{offset.value=0;refresh()},{immediate:true});
async function open(key){
 const rev=++generation;detail.value=null;selected.value=[];
 try{const data=await api(scope('/assisted/inbox/'+key));if(rev===generation)detail.value=data;}catch(e){if(rev===generation)message.value=e.message}
}
async function run(mode){
 const rev=generation, key=detail.value.protocol;busy.value=true;
 try{
 const result=await api(scope('/assisted/inbox/'+key+'/'+mode),{method:'POST',body:{positions:selected.value,period:props.period}});
 if(rev!==generation)return;
 if(mode==='preview')message.value='Prévia nº '+result.id+' · '+result.status+'. Confira o lote em Importações fiscais.';
 else {await refresh();message.value='Lote devolvido à fila.'}
 }catch(e){if(rev===generation)message.value=e.message}finally{busy.value=false}
}
</script>
<template><section class="panel"><header class="section-heading"><h2>Recepção de integrações</h2><button class="button" @click="refresh">Atualizar</button></header><p role="status">{{message}}</p>
<table><thead><tr><th>Recebido em</th><th>Fonte</th><th>Estabelecimento</th><th>Arquivo</th><th>Estado</th></tr></thead><tbody><tr v-for="b in batches" :key="b.protocol"><td>{{new Date(b.created).toLocaleString('pt-BR')}}</td><td>{{b.origin}}</td><td>{{b.establishment}}</td><td><button class="button small" @click="open(b.protocol)">{{b.filename}}</button></td><td>{{b.state}}</td></tr></tbody></table>
<p v-if="!batches.length">Nenhum lote neste ambiente.</p>
<button class="button" :disabled="!offset" @click="offset-=100;refresh()">Anterior</button> <button class="button" :disabled="batches.length<100" @click="offset+=100;refresh()">Próxima</button>
<div v-if="detail"><h3>Protocolo {{detail.protocol}}</h3><p>{{detail.detail}}</p><table><thead><tr><th>Selecionar</th><th>Arquivo</th><th>Leiaute</th><th>Competência</th><th>Resultado</th></tr></thead><tbody><tr v-for="f in detail.files" :key="f.position"><td><input type="checkbox" v-model="selected" :value="f.position" :disabled="f.state!=='disponivel'||f.competence!==period||env!=='beta-producao'"></td><td>{{f.filename}}</td><td>{{f.layout}} {{f.version}}</td><td>{{f.competence}}</td><td>{{f.detail||f.state}}<details v-if="f.calculated?.length"><summary>Cálculo do Escritura por item</summary><p v-for="r in f.calculated" :key="r.item+r.tax">Item {{r.item}} · {{r.tax}} · {{r.amount==null?'Sem cálculo':(r.amount/100).toLocaleString('pt-BR',{style:'currency',currency:'BRL'})}} · {{r.reason}} <span v-if="r.rule">· Regra {{r.rule}} v{{r.version}}</span></p></details></td></tr></tbody></table><div class="actions" v-if="can('fiscal.imports','import')"><button class="button" :disabled="busy" @click="run('reprocess')">Reprocessar</button><button class="button primary" :disabled="!selected.length||busy" @click="run('preview')">Preparar prévia</button><button class="button" @click="navigate('imports')">Importações fiscais</button></div></div></section></template>
