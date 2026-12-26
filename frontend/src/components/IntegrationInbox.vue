<script setup>
import {nextTick,ref,watch} from 'vue';
import Icon from './Icon.vue';
import {dateTime} from '../lib/assisted-presentation';
import {api,can,scope,state,navigate} from '../lib/workspace';
const props=defineProps({env:String,period:String});
const postingLabel={pending:'Escrituração na fila',booked:'Escriturado',existing:'Já escriturado',review:'Conferência fiscal'};
const batches=ref([]),detail=ref(null),selected=ref([]),message=ref(''),offset=ref(0),busy=ref(false);
const selectedKey=ref(''), reading=ref(false), detailHeading=ref(null), queueMode=ref('context'), sourceOrigin=ref('all');
const originLabel={'ERP':'ERP / API','Agente':'Monitor / Agente','NF-Stock':'NF-Stock'};
const environmentLabel={documental:'Recepção documental', 'beta-producao':'BETA · documentos reais', 'piloto-producao-restrita':'PILOTO · teste'};
function canPrepare(file){return file.preparation_allowed===true&&file.competence===props.period&&!['booked','existing'].includes(file.automatic_posting?.status)&&(queueMode.value==='documental'||props.env==='beta-producao');}
function changeQueue(){offset.value=0;refresh();}
const units=ref([]),unit=ref(null),token=ref('');
let generation=0;
async function loadUnits(){
 const rev=generation;try{const all=await api(scope('/masters/establishment'));if(rev===generation)units.value=all.filter(x=>x.active)}catch(e){if(rev===generation)message.value=e.message}
}
async function issue(){
 const rev=generation;busy.value=true;token.value='';
 try{const r=await api(scope('/integrations/credentials'),{method:'POST',body:{scopes:['assisted:ingest'],establishment_id:unit.value}});
 if(rev===generation)token.value=r.token}catch(e){if(rev===generation)message.value=e.message}finally{busy.value=false}
}

async function refresh(){
 const rev=++generation; detail.value=null;selectedKey.value='';reading.value=false;selected.value=[];message.value='';batches.value=[];
 if(!state.companyId)return;
 try{const data=await api(scope('/assisted/inbox?'+new URLSearchParams({env:queueMode.value==='documental'?'documental':props.env,offset:offset.value,origin:sourceOrigin.value})));if(rev===generation)batches.value=data;}catch(e){if(rev===generation)message.value=e.message}
}
watch(()=>[state.companyId,props.env,props.period],()=>{offset.value=0;token.value='';unit.value=null;units.value=[];refresh()},{immediate:true});
async function open(key){
 const rev=++generation;detail.value=null;selected.value=[];selectedKey.value=key;reading.value=true;message.value='';
 try {
  const data=await api(scope('/assisted/inbox/'+key));
  if(rev===generation){
   detail.value=data;
   if(matchMedia('(max-width: 950px)').matches) nextTick(()=>detailHeading.value?.focus());
  }
 } catch(e){if(rev===generation)message.value=e.message;}
 finally{if(rev===generation)reading.value=false;}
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
<template>
  <section class="rtc-workbench-head rtc-panel-heading">
    <div><h2>Recepção de integrações</h2><p class="rtc-note">Acompanhe a entrada e o processamento de arquivos enviados ao Escritura.</p></div>
    <div class="rtc-inline-actions">
      <label>Fila de recepção<select v-model="queueMode" @change="changeQueue"><option value="context">Ambiente selecionado + documental</option><option value="documental">Somente recepção documental (ERP / Monitor)</option></select></label>
      <label>Origem<select aria-label="Origem da recepção" v-model="sourceOrigin" @change="changeQueue"><option value="all">Todas</option><option v-for="(name,id) in originLabel" :key="id" :value="id">{{name}}</option></select></label>
      <button class="button small" type="button" @click="refresh"><Icon name="refresh" :size="14"/> Atualizar</button>
    </div>
  </section>
  <details v-if="can('system.integrations','create')" class="panel rtc-credential"
    @toggle="e=>{if(e.target.open)loadUnits();else token=''}">
    <summary>Credencial de recepção</summary>
    <div class="rtc-editor-form">
      <label>Estabelecimento <select v-model="unit"><option :value="null">CNPJ principal da empresa ativa</option><option v-for="u in units" :key="u.id" :value="u.id">{{u.tax_id}} · {{u.name}}</option></select></label>
      <button class="button small" type="button" :disabled="busy" @click="issue">Emitir credencial até revogação</button>
      <button v-if="can('system.companies','edit')" class="text-button" @click="state.receptionCompany={companyId:state.companyId,uid:state.session.user.id,tab:'integrations'};navigate('companies')">Gerenciar credenciais e limites</button>
      <label v-if="token">Copie agora para a instalação ou ERP autorizado <input readonly :value="token" @focus="$event.target.select()"></label>
    </div>
  </details>
  <p v-if="message" class="message subtle" role="status">{{message}}</p>
  <div class="rtc-workbench rtc-inbox">
    <section class="panel rtc-queue">
      <header class="rtc-block-heading"><h3>Fila de lotes</h3></header>
      <p v-if="!batches.length" class="rtc-empty">Nenhum lote nesta fila.</p>
      <ul class="rtc-picker">
        <li v-for="batch in batches" :key="batch.protocol">
          <button type="button" :aria-current="selectedKey === batch.protocol ? 'true' : undefined" @click="open(batch.protocol)">
            <strong>{{ batch.filename }}</strong>
            <span class="badge rtc-status" :data-tone="['erro','rejeitado'].includes(batch.state) ? 'exception' : 'neutral'">{{ batch.state }}</span>
            <small>{{ originLabel[batch.origin] || batch.origin }} · {{ batch.establishment }} · {{ environmentLabel[batch.env] || batch.env }} · {{ dateTime(batch.created) }}</small>
          </button>
        </li>
      </ul>
      <div class="table-footer rtc-footer">
        <button class="button small" type="button" :disabled="!offset" @click="offset-=100;refresh()">Anterior</button>
        <button class="button small" type="button" :disabled="batches.length<100" @click="offset+=100;refresh()">Próxima</button>
      </div>
    </section>
    <section v-if="detail" class="panel rtc-workbench-detail">
      <header class="rtc-panel-heading">
        <div><h3 ref="detailHeading" tabindex="-1">{{ detail.filename }}</h3><p class="rtc-note rtc-wrap">Protocolo {{ detail.protocol }}</p></div>
        <a v-if="can('fiscal.imports','export')" class="text-button" :href="'/api'+scope('/assisted/inbox/'+detail.protocol+'/original')" download>Baixar original</a>
      </header>
      <dl class="rtc-flow-values">
        <div><dt>Origem</dt><dd>{{ originLabel[detail.origin] || detail.origin }}</dd></div>
        <div><dt>Modo do lote</dt><dd>{{ environmentLabel[detail.env] || detail.env }}</dd></div>
        <div><dt>Recebido em</dt><dd>{{ dateTime(detail.created) }}</dd></div>
        <div><dt>Processamento</dt><dd>{{ detail.state }}</dd></div>
        <div><dt>Estabelecimento</dt><dd>{{ detail.establishment }}</dd></div>
      </dl>
      <p v-if="detail.detail" class="rtc-job-detail"><strong>Resultado do processamento</strong> {{ detail.detail }}</p>
      <div class="rtc-panel-heading rtc-detail-section">
        <h3>Arquivos do lote</h3>
        <div v-if="can('fiscal.imports','import')" class="rtc-inline-actions">
          <button class="text-button" type="button" :disabled="busy" @click="run('reprocess')">Reprocessar</button>
          <button class="button small" type="button" :disabled="!selected.length||busy" @click="run('preview')">Preparar prévia</button>
          <button class="text-button" type="button" @click="navigate('imports')">Importações fiscais</button>
        </div>
      </div>
      <p v-if="!detail.files.length" class="rtc-note">Nenhum arquivo disponível neste lote.</p>
      <ul class="rtc-file-list">
        <li v-for="file in detail.files" :key="file.position">
          <div class="rtc-panel-heading">
            <label class="rtc-inline-check">
              <input type="checkbox" v-model="selected" :value="file.position" :disabled="!canPrepare(file)"> {{ file.filename }}
            </label>
            <a v-if="can('fiscal.imports','export')" class="text-button" :href="'/api'+scope('/assisted/inbox/'+detail.protocol+'/original?position='+file.position)" download>Baixar arquivo</a>
          </div>
          <p class="rtc-note">{{ [file.layout, file.version, file.competence, file.document_environment ? environmentLabel[file.document_environment] : null].filter(Boolean).join(' · ') }}</p>
          <p>{{ postingLabel[file.automatic_posting?.status] || file.detail || file.state }}</p>
          <p v-if="file.document_environment==='piloto-producao-restrita'" class="rtc-note">XML de teste: preservado para consulta, sem escrituração.</p>
          <p v-if="file.automatic_posting?.reason" class="rtc-note">{{file.automatic_posting.reason}}</p>
          <details v-if="file.calculated?.length">
            <summary>Cálculo do Escritura por item</summary>
            <p v-for="result in file.calculated" :key="result.item+result.tax">Item {{result.item}} · {{result.tax}} · {{result.amount==null?'Sem cálculo':(result.amount/100).toLocaleString('pt-BR',{style:'currency',currency:'BRL'})}} · {{result.reason}} <span v-if="result.rule">· Regra {{result.rule}} v{{result.version}}</span></p>
          </details>
        </li>
      </ul>
    </section>
    <section v-else class="panel rtc-detail-empty">
      <Icon :name="reading ? 'loading' : 'folder'" :size="24"/>
      <h3>{{ reading ? 'Carregando lote…' : 'Detalhe do lote' }}</h3>
      <p v-if="!reading" class="rtc-note">Selecione um lote para ver origem, processamento e arquivos.</p>
    </section>
  </div>
</template>
