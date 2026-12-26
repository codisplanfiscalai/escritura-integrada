<script setup>
import {ref,computed,watch,onUnmounted} from 'vue';
import ManualServiceDocument from '../components/ManualServiceDocument.vue';
import DocumentPreview from '../components/DocumentPreview.vue';
import DateInput from '../components/DateInput.vue';
import Icon from '../components/Icon.vue';
import {useSuggestedCompetence} from '../lib/context-preferences.js';
import BaseModal from '../components/BaseModal.vue';
import SectionTabs from '../components/SectionTabs.vue';
import ServiceProfileEditor from '../components/ServiceProfileEditor.vue';
import {state,company,api,scope,can,writable,navigate,ask,notify} from '../lib/workspace';
import {money,date,taxId,uid} from '../lib/format';
const props=defineProps({integration:Boolean,operation:String});
const embedded = computed(()=>!!props.operation);
const tab=ref(props.operation||'outgoing'),target=ref(''),partner=ref(''),municipality=ref(''),situation=ref(''),retention=ref('');
const period=ref(state.period),day=ref(state.period+'-01');
useSuggestedCompetence(state,period);
const registration=ref('registered'), documentForm=ref(null), auxiliary=ref(null), detailTab=ref('document');
const serviceSummary=computed(()=>rows.value.reduce((summary,row)=>{
  summary.count++; if(row.booking==='booked')summary.booked++;else summary.pending++;
  summary.value+=Math.round(Number(row.service?.declared?.gross||0)*100);
  if(row.booking==='booked'&&row.fiscal_values?.accounting!=null){summary.bookKnown++;summary.bookValue+=Math.round(Number(row.fiscal_values.accounting)*100);}
  return summary;
},{count:0,booked:0,pending:0,value:0,bookKnown:0,bookValue:0}));
const serviceTabs=[{id:'document',label:'Documento'},{id:'taxes',label:'Valores e tributos'},{id:'sources',label:'Origem e histórico'}];
const rows=ref([]),targets=ref([]),selected=ref([]),detail=ref(null),profile=ref(false),results=ref([]),intent=ref(null),report=ref(null);
const journal=ref(null),busy=ref(false),error=ref(''),reportKind=ref('provided'),reason=ref(''),chosen=ref(''),field=ref('base'),amount=ref('');
let generation=0;
const tabs=[{id:'outgoing',label:'Prestados'},{id:'incoming',label:'Tomados'},{id:'review',label:'Pendências de vínculo'}];
const statuses={received:'Recebida',event_review:'Evento a conferir',cancelled:'Cancelada',substituted:'Substituída',unlinked_event:'Evento sem nota',
  pending:'Pendente',reviewed:'Revisada',booked:'Escriturada',not_applicable:'Sem movimento',integrated:'Contabilizada',reversed:'Estornada',ready:'Pronto',ignored:'Já processado',review:'Revisar'};
const labels={gross:'Valor bruto',discount_conditional:'Desconto condicionado',discount_unconditional:'Desconto incondicionado',deductions:'Deduções',base:'Base do ISS',
  rate:'Alíquota aplicada (%)',dps_rate:'Alíquota na DPS (%)',iss:'ISS',iss_withheld:'ISS retido',inss:'INSS retido',irrf:'IRRF retido',csll:'CSLL retida',
  pis:'PIS retido',cofins:'Cofins retida',total_withheld:'Total retido',net:'Valor líquido'};
const reviewTarget=ref(''),eventPostingDate=ref('');
const retFields=['iss_withheld','inss','irrf','csll','pis','cofins'];
watch(()=>props.operation, value=>{if(value){tab.value=value;registration.value='registered';}},{flush:'sync'});
const filters=computed(()=>({direction:registration.value==='review'?'review':tab.value,target:target.value,partner:partner.value,municipality:municipality.value,situation:situation.value,retention:retention.value,...(!props.integration&&tab.value!=='review'?{registration:registration.value==='review'?'':registration.value}:{})}));
const query=computed(()=>new URLSearchParams({period:period.value,...filters.value}).toString());
const title=computed(()=>props.integration?'Integração contábil de serviços':'Escrituração de serviços');
const format=(v,k)=>v==null?'Ausente':k==='rate'||k==='dps_rate'?String(v).replace('.',','):money(Math.round(Number(v)*100));
const statusesOf=r=>[statuses[r.situation],r.event_without_movement?.no_movement?'Escriturada sem movimento':statuses[r.booking]||'Recebida',statuses[r.accounting]];
const extraConfirmations=computed(()=>state.session?.operational_settings?.require_extra_confirmations);
const separateReview=computed(()=>state.session?.operational_settings?.require_separate_document_review);
const eligible=r=>props.integration?r.booking==='booked'&&!r.problem&&!r.event_without_movement?.no_movement:!r.problem&&r.booking!=='booked'&&
  !(r.manual&&r.booking==='pending'&&separateReview.value);
const canReviewEvent=r=>!props.integration&&r.can_register_without_movement&&can('fiscal.documents','read')&&
  can('fiscal.documents','edit')&&writable('fiscal.documents','book',r.period)&&
  (r.document_id||can('fiscal.imports','import')&&can('fiscal.documents','create'));
const selectAll=computed({get:()=>rows.value.some(eligible)&&rows.value.filter(eligible).every(r=>selected.value.includes(r.ref)),
  set:v=>{selected.value=v?rows.value.filter(eligible).map(r=>r.ref):[];}});
const reportQuery=computed(()=>{
 const {registration:_,...criteria}=filters.value;
 return new URLSearchParams({period:period.value,...criteria,
  direction:reportKind.value==='provided'?'outgoing':reportKind.value==='taken'?'incoming':tab.value==='review'?'':tab.value}).toString();
});
const reportUrl=format=>'/api'+scope('/service-books/reports/'+reportKind.value+'?'+reportQuery.value+'&format='+format);
const sourceUrl=(id,fmt)=>'/api'+scope('/service-books/sources/'+id+'/'+fmt);
const sourceFor=r=>r.sources?.find(s=>s.source_id===r.source)||r.sources?.[0];
function preview(r,source=sourceFor(r)){
 if(!source||!r.number)return;
 auxiliary.value={url:sourceUrl(source.source_id,'pdf'),title:'DANFSe · documento '+r.number,
   subtitle:`${company.value?.code} · ${company.value?.name} · competência ${r.period}`};
}
function editManual(row=null){
 if(state.editor)return;
 documentForm.value={direction:row?.direction||tab.value,period:row?.period||period.value,row,
   targets:targets.value.length?targets.value:[company.value.tax_id]};
 state.editor={name:'Documento fiscal de serviços',companyId:state.companyId};
}
function closeManual(){
 if(!documentForm.value)return;
 documentForm.value=null;
 if(state.editor?.name==='Documento fiscal de serviços')state.editor=null;
}
async function savedManual(saved){
 closeManual();detail.value=null;registration.value='registered';tab.value=saved.direction;
 period.value=saved.period;await load();
}
async function reviewRegistered(row){
 if(busy.value)return;
 const answer=await ask({title:'Registrar conferência',message:'Confira os dados e os valores da NFS-e '+row.number+'.',
   confirmLabel:'Marcar como conferida'});
 if(!answer)return;
 busy.value=true;error.value='';
 try{await api(scope('/documents/'+row.document_id+'/review'),{method:'POST',body:{version:row.version,reason:'Conferência do documento de serviços.'}});
   notify('Conferência registrada.');await load();
 }catch(e){error.value=e.message;}finally{busy.value=false;}
}
async function reverseManual(row){
 const reason=await ask({title:'Reverter escrituração',message:'A nota manual volta à conferência.',inputLabel:'Justificativa',
  required:true,confirmLabel:'Reverter escrituração',danger:true});
 if(!reason)return;
 busy.value=true;error.value='';
 try{
   await api(scope('/documents/'+row.document_id+'/reverse'),{method:'POST',body:{version:row.version,date:row.posting_date,reason,idempotency_key:uid()}});
   notify('Escrituração revertida.');await load();
 }catch(e){error.value=e.message;}finally{busy.value=false;}
}
async function load(){const g=++generation;busy.value=true;error.value='';selected.value=[];detail.value=null;intent.value=null;report.value=null;journal.value=null;
 try{const r=await api(scope('/service-books?'+query.value));if(g===generation){rows.value=r.rows;targets.value=r.establishments;}}
 catch(e){if(g===generation){error.value=e.message;rows.value=[];}}finally{if(g===generation)busy.value=false;}}
watch(()=>[state.companyId,state.period,state.session?.user?.id],()=>{++generation;period.value=state.period;day.value=period.value+'-01';target.value='';profile.value=false;results.value=[];},{flush:'sync'});
watch(()=>[query.value,state.companyId,state.tab],()=>{results.value=[];load();},{immediate:true});
watch(tab,v=>{reportKind.value=v==='outgoing'?'provided':v==='incoming'?'taken':'pending';});
onUnmounted(()=>{generation++;closeManual();});
async function showReport(r){
 const match=rows.value.find(x=>r.document_id?x.document_id===r.document_id:x.ref===r.ref);
 if(match){show(match);return;}
 if(r.document_id){try{show(await api(scope('/service-books/record/'+r.document_id)));}catch(e){error.value=e.message;}}
}
watch(()=>[state.serviceDocument?.id,state.companyId,state.tab],async()=>{
 const link=state.serviceDocument;
 if(!link?.service||link.companyId!==state.companyId||state.tab!=='documents'||props.integration)return;
 state.serviceDocument=null;
 tab.value=link.direction||'outgoing';period.value=link.period||state.period;
 await load();
 if(link.companyId===state.companyId)await showReport({document_id:link.id});
},{immediate:true});
watch(()=>[state.receptionServices,state.tab],async()=>{
 const link=state.receptionServices;
 if(!link||props.integration||state.tab!=='documents'||link.companyId!==state.companyId||link.uid!==state.session.user.id)return;
 state.receptionServices=null;
 tab.value=link.rows[0]?.direction||'review';period.value=link.period;
 await load();
 if(link.companyId!==state.companyId)return;
 day.value=link.day;results.value=link.pending.map(r=>({number:r.nsu,result:'review',reason:r.reason}));await prepare(link.rows);
},{immediate:true});
watch(period,v=>{day.value=v+'-01';});
function show(r){if(!r)return;detailTab.value='document';detail.value=r;eventPostingDate.value=r.posting_date||(r.issue_date?.slice(0,7)===r.period?r.issue_date:day.value);reviewTarget.value=r.target||'';reason.value='';chosen.value=r.sources?.[0]?.sha256||'';amount.value='';}
async function run(path,body){const g=generation;busy.value=true;error.value='';
 try{const r=await api(scope('/service-books/'+path),{method:'POST',body});return g===generation?r:null;}
 catch(e){if(g===generation)error.value=e.message;return null;}finally{if(g===generation)busy.value=false;}}
async function prepare(items,all=false){
 if(!items.length)return;
 const selection=Object.fromEntries(items.map(r=>[r.ref,r.revision]));
 const body={period:period.value,posting_date:day.value,reason:'',...(all?{filters:filters.value,reviewed:selection}:{selection})};
 if(props.integration){const docs=items.map(r=>r.document_id);const p=await run('accounting/preview',{period:period.value,documents:docs});
  if(!p)return;intent.value={items,preview:p.results,body:{period:period.value,documents:docs,fingerprints:Object.fromEntries(p.results.filter(x=>x.fingerprint).map(x=>[x.document_id,x.fingerprint]))}};
 }else intent.value={items,body};
 detail.value=null;
}
async function confirm(){const r=await run(props.integration?'accounting/confirm':'confirm',intent.value.body);if(r){await load();results.value=r.results;}}
async function apply(path,extra){const r=await run(path,{period:period.value,ref:detail.value.ref,document_id:detail.value.document_id,version:detail.value.version,
 revision:detail.value.revision,reason:reason.value,...extra});if(r)await load();}
async function registerEvent(){
 const r=detail.value;
 if(!r||!canReviewEvent(r)||!reason.value.trim()||!eventPostingDate.value||busy.value)return;
 const result=await run('event-without-movement',{period:r.period,ref:r.ref,revision:r.revision,posting_date:eventPostingDate.value,reason:reason.value.trim()});
 if(result){notify('Evento registrado sem movimento. O original foi preservado.');registration.value='registered';await load();}
}
async function getReport(){const g=generation;try{const r=await api(scope('/service-books/reports/'+reportKind.value+'?'+reportQuery.value));if(g===generation)report.value=r;}catch(e){if(g===generation)error.value=e.message;}}
async function getJournal(id){const g=generation;try{const r=await api(scope('/service-books/journals/'+id));if(g===generation)journal.value=r;}catch(e){if(g===generation)error.value=e.message;}}
const stateName=s=>statuses[s]||s;
defineExpose({ editManual,load,openProfiles:()=>{profile.value=true;} });
</script>
<template><div class="service-books" :class="{view:!embedded}">
<header v-if="!embedded" class="view-heading"><div><div class="eyebrow">{{company?.code}} · {{company?.name}}</div><h1>{{title}}</h1></div>
<div class="actions"><button class="button" @click="load" :disabled="busy"><Icon name="refresh"/> Atualizar</button>
<button v-if="can('fiscal.parameters','edit')" class="button" @click="profile=true">Perfis por vigência</button>
<button v-if="!integration&&can('fiscal.imports','import')" class="button" @click="navigate('imports')"><Icon name="upload"/> Importar arquivos</button>
<button v-if="!integration&&tab!=='review'&&writable('fiscal.documents','create',period)" class="button primary" :disabled="!!state.editor" @click="editManual()"><Icon name="plus"/> Nova NFS-e manual</button></div></header>
<SectionTabs v-if="!embedded" id="service-book" label="Livros de serviços" v-model="tab" :tabs="tabs"/>
<div v-if="embedded" class="summary-strip"><div><Icon name="documents"/><strong>{{serviceSummary.count}}</strong><span>documentos</span></div>
<div><span class="dot amber"></span><strong>{{serviceSummary.pending}}</strong><span>a conferir</span></div>
<div><span class="dot green"></span><strong>{{serviceSummary.booked}}</strong><span>escriturados</span></div>
<div class="push-right"><span>Total documental</span><strong>{{money(serviceSummary.value)}}</strong></div><div><span>Valor escriturado</span><strong>{{serviceSummary.bookKnown?money(serviceSummary.bookValue):'—'}}</strong></div></div>
<section class="panel book-panel"><div class="service-filters">
<label>Competência<input type="month" v-model="period"/></label>
<label class="service-search">Pesquisar documento<input type="search" v-model="partner" placeholder="Número, chave, nome ou CPF/CNPJ"/></label>
<label v-if="!integration&&tab!=='review'">Exibir<select v-model="registration"><option value="registered">Lançamentos fiscais</option><option value="reception">XMLs a escriturar</option><option value="">Todos</option><option value="review">Pendências de vínculo</option></select></label>
<label>Estabelecimento<select v-model="target"><option value="">Todos</option><option v-for="t in targets" :key="t" :value="t">{{taxId(t)}}</option></select></label>
<details class="service-advanced"><summary>Mais filtros</summary><div class="service-filters">
<label>Município de incidência<input v-model="municipality" placeholder="Código IBGE"/></label>
<label>Situação da nota<select v-model="situation"><option value="">Todas</option><option v-for="s in ['received','cancelled','substituted','event_review','unlinked_event']" :key="s" :value="s">{{statuses[s]}}</option></select></label>
<label>Retenção<select v-model="retention"><option value="">Todas</option><option v-for="k in retFields" :key="k" :value="k">{{labels[k]}}</option></select></label>
</div></details></div>
<div v-if="selected.length" class="actions book-actions">
<button class="button primary" v-if="can(integration?'accounting.journals':'fiscal.documents',integration?'create':'book')" :disabled="busy" @click="prepare(rows.filter(r=>selected.includes(r.ref)))">{{integration?'Prévia contábil':'Escriturar selecionados'}} ({{selected.length}})</button></div>
<p v-if="error" class="message error" role="alert">{{error}}</p>
<div class="table-scroll"><table><thead><tr><th><input type="checkbox" aria-label="Selecionar aptas" v-model="selectAll"/></th><th>Nota</th><th>Emissão</th><th>Contraparte</th><th>Valor declarado</th><th>ISS retido declarado</th><th>Situação da nota</th><th>Escrituração</th><th>Contábil</th><th>Ações</th></tr></thead>
<tbody><tr v-for="r in rows" :key="r.ref"><td><input type="checkbox" v-model="selected" :value="r.ref" :disabled="!eligible(r)" :aria-label="'Selecionar '+r.number"/></td>
<td><button class="text-button" @click="show(r)">{{r.number||'Evento'}}</button><small v-if="r.manual">Manual</small></td>
<td>{{date(r.issue_date)}}</td><td>{{r.partner||'A identificar'}}</td><td>{{format(r.service?.declared?.gross)}}<small v-if="r.event_without_movement?.no_movement">Escriturado: {{money(0)}}</small></td><td>{{r.service?.iss_mode==='1'?'Não aplicável':format(r.service?.declared?.iss_withheld)}}<small v-if="r.event_without_movement?.no_movement">Escriturado: {{money(0)}}</small></td>
<td v-for="(s,i) in statusesOf(r)" :key="i">{{s}}</td><td><div class="service-row-actions">
<button class="button small" @click="show(r)">Consultar</button><button class="button small" v-if="canReviewEvent(r)" @click="show(r);detailTab='sources'">Registrar evento</button>
<button class="button small" v-if="!integration&&r.manual&&r.booking!=='booked'&&writable('fiscal.documents','edit',r.period)" @click="editManual(r)">Editar</button>
<button class="button small" v-if="!integration&&r.manual&&r.booking==='pending'&&can('fiscal.documents','edit')" @click="reviewRegistered(r)">Conferir</button>
<button class="button small" v-if="!integration&&eligible(r)&&can('fiscal.documents','book')" @click="prepare([r])">Escriturar</button>
<button class="button small" v-if="r.number&&sourceFor(r)&&can('fiscal.documents','export')" @click="preview(r)">DANFSe</button>
<a v-if="sourceFor(r)&&can('fiscal.documents','export')" class="button small" :href="sourceUrl(sourceFor(r).source_id,'xml')">XML</a>
</div></td></tr></tbody></table></div>
<p v-if="!rows.length&&!busy">Nenhum documento nos filtros selecionados.</p>
<ul v-if="results.length" aria-label="Resultado por documento"><li v-for="(r,i) in results" :key="i">{{r.number||r.document_id}} · {{stateName(r.result)}} {{r.reason||''}}</li></ul></section>
<details v-if="can('fiscal.reports','read')" class="panel book-panel"><summary>Relatórios de serviços</summary><div class="actions">
<select v-model="reportKind" aria-label="Relatório"><option value="provided">Prestados</option><option value="taken">Tomados</option><option value="retentions">Retenções</option><option value="pending">Pendências</option><option v-if="can('accounting.journals','read')" value="reconciliation">Fiscal × contábil</option></select>
<button class="button" @click="getReport">Conferir relatório</button><template v-if="can('fiscal.reports','export')"><a v-for="fmt in ['csv','xlsx','pdf']" :key="fmt" class="button small" :href="reportUrl(fmt)">{{fmt.toUpperCase()}}</a></template></div>
<div v-if="report" class="table-scroll"><h3>{{report.title}}</h3><table><thead><tr><th>Documento</th><th>Contraparte</th><th>Fiscal</th><template v-if="reportKind==='retentions'"><th v-for="k in retFields" :key="k">{{labels[k]}}</th></template><th v-if="reportKind==='reconciliation'">Contábil</th><th>Conferência</th></tr></thead><tbody><tr v-for="(r,i) in report.rows" :key="i"><td><button class="button small" @click="showReport(r)">{{r.document||'Evento'}}</button></td><td>{{r.partner_name}}</td><td>{{r.total_cents==null?'Ausente':money(r.total_cents)}}</td><template v-if="reportKind==='retentions'"><td v-for="k in retFields" :key="k">{{r[k+'_cents']==null?'—':money(r[k+'_cents'])}}</td></template><td v-if="reportKind==='reconciliation'"><button v-if="r.lancamento" class="button small" @click="getJournal(r.lancamento)">#{{r.lancamento}} · {{money(r.contabil_cents)}}</button><span v-else>Pendente</span></td><td>{{reportKind==='reconciliation'?'Diferença '+(r.diferenca_cents==null?'pendente':money(r.diferenca_cents)):r.pendencia||r.movimento}}</td></tr></tbody></table><strong>Total fiscal {{report.totals.total_cents==null?'Ausente':money(report.totals.total_cents)}}</strong></div></details>
<BaseModal v-if="detail" wide :title="'Consultar NFS-e · '+(detail.number||'Evento')" :subtitle="`${company?.name} · competência ${detail.period}`" @close="detail=null">
<SectionTabs id="service-detail" label="Documento de serviços" v-model="detailTab" :tabs="serviceTabs"/>
<div v-show="detailTab==='document'" class="service-detail-section"><p class="mono wrap-anywhere">{{detail.access_key || detail.service?.verification_code}}</p>
<p>{{detail.issuer?.name}} {{detail.issuer?.tax_id}} → {{detail.recipient?.name}} {{detail.recipient?.tax_id}}</p><p>{{detail.service?.service_code}} {{detail.service?.description}} · Município {{detail.service?.municipality||'ausente'}} {{detail.service?.municipality_name}}</p><p>Emissão {{detail.issue_date||'ausente'}} · Competência declarada {{detail.declared_competence||'ausente'}} · Responsável pelo ISS retido {{detail.service?.iss_responsible||'ausente'}}</p>
<div v-if="detail.direction==='review'&&detail.situation!=='unlinked_event'&&can('fiscal.documents','edit')" class="actions"><label>Estabelecimento da operação<select v-model="reviewTarget"><option value="">Selecione</option><option v-for="t in targets" :key="t">{{t}}</option></select></label><label>Justificativa do vínculo<input v-model="reason"/></label><button class="button" :disabled="busy||!reviewTarget||!reason" @click="apply('classify',{target:reviewTarget})">Conferir vínculo pelo documento</button></div><p v-if="detail.financial_pending">{{detail.financial_pending}}</p><p v-if="detail.assisted_pending" class="message warning">{{detail.assisted_pending}}</p><p v-if="detail.problem" class="message warning">{{detail.problem}}</p></div><div v-show="detailTab==='taxes'" class="service-detail-section table-scroll"><table><thead><tr><th>Campo</th><th>{{detail.manual?'Informado na nota':'Declarado no XML'}}</th><th>Escriturado</th><th>Justificativa</th></tr></thead><tbody><tr v-for="(label,k) in labels" :key="k"><td>{{label}}</td><td>{{(detail.service?.not_applicable?.includes(k)||k==='iss_withheld'&&detail.service?.iss_mode==='1')?'Não aplicável':format(detail.service?.declared?.[k],k)}}</td><td>{{detail.fiscal_values?.[k==='gross'?'accounting':k]!=null?format(detail.fiscal_values[k==='gross'?'accounting':k]):'—'}}</td><td>{{detail.service?.adjustments?.[k==='gross'?'accounting':k]?.reason||''}}</td></tr></tbody></table></div>
<div v-show="detailTab==='sources'" class="service-detail-section">
<h3>Origens e eventos</h3><p v-if="detail.manual">Lançamento manual no livro fiscal.</p><div v-for="s in detail.sources" :key="s.source_id" class="actions"><span>{{s.channel}} · {{s.reference}}</span><template v-if="can('fiscal.documents','export')"><a :href="sourceUrl(s.source_id,'xml')">XML</a><button v-if="detail.number" class="button small" @click="preview(detail,s)">Visualizar DANFSe</button></template></div>
<p v-if="!detail.number">DANFSe indisponível para evento ou documento sem identificação completa.</p>
<p v-for="e in detail.events" :key="e.source_id">{{stateName(e.event_kind)}} · {{e.event_date||''}} {{e.replacement?' · Substituta '+e.replacement:''}} <a v-if="e.file_id&&can('fiscal.documents','export')" :href="sourceUrl(e.source_id,'xml')">XML do evento</a></p>
<p v-if="detail.document_id">Registro fiscal #{{detail.document_id}} · {{stateName(detail.booking)}} <button class="button small" v-if="detail.journal_id&&can('accounting.journals','read')" @click="getJournal(detail.journal_id)">Lançamento #{{detail.journal_id}}</button></p>
<label v-if="detail.document_id||detail.versions?.length>1||canReviewEvent(detail)">Justificativa da revisão<input v-model="reason"/></label>
<div v-if="detail.versions?.length>1&&!detail.document_id" class="actions"><select v-model="chosen"><option v-for="v in detail.versions" :key="v">{{v}}</option></select><button class="button" :disabled="!reason||busy" @click="apply('versions',{sha256:chosen})">Selecionar versão</button></div>
<div v-if="detail.document_id&&!detail.journal_id&&!detail.event_without_movement?.no_movement&&can('fiscal.documents','edit')" class="actions"><select v-model="field"><option value="base">Base</option><option value="iss">ISS</option><option value="iss_withheld">ISS retido</option><option value="accounting">Valor contábil</option></select><input type="number" step=".01" min="0" v-model="amount" aria-label="Valor ajustado"/><button class="button" :disabled="!reason||amount===''||busy" @click="apply('adjust',{field,value:String(amount)})">Registrar ajuste</button></div>
<div v-if="detail.booking==='booked'&&['cancelled','substituted'].includes(detail.situation)&&!detail.correction?.date&&!detail.event_without_movement?.no_movement" class="actions"><label>Data da correção<input type="date" v-model="day"/></label><button class="button" :disabled="busy||!reason" @click="apply('correct',{date:day})">Corrigir escrituração e estornar lançamento vinculado</button></div>
<div v-if="canReviewEvent(detail)" class="message warning"><div><strong>Evento antes da escrituração</strong><p>Confira o XML e registre somente a ocorrência. Não haverá base fiscal, lançamento contábil, título financeiro ou estorno de movimento inexistente.</p><label>Data do registro<DateInput v-model="eventPostingDate" :disabled="!!detail.document_id" required/></label><button class="button primary" :disabled="busy||!reason.trim()||!eventPostingDate" @click="registerEvent">Registrar sem movimento</button></div></div><p v-if="detail.event_without_movement?.no_movement">Evento registrado sem movimento em {{detail.event_without_movement.date}} · {{detail.event_without_movement.reason}}. Os valores originais permanecem no XML.</p><p v-if="detail.correction?.date">Correção registrada em {{detail.correction.date}} · {{detail.correction.reason}}</p></div>
<p v-if="error" class="message error">{{error}}</p>
<template #footer><button class="button" @click="detail=null">Fechar</button><button v-if="!integration&&detail.manual&&detail.booking==='booked'&&!detail.journal_id&&can('fiscal.documents','reverse')" class="button" @click="reverseManual(detail)">Reverter escrituração</button><button class="button primary" v-if="eligible(detail)&&can(integration?'accounting.journals':'fiscal.documents',integration?'create':'book')" :disabled="busy" @click="prepare([detail])">{{integration?'Prévia contábil':'Escriturar'}}</button></template></BaseModal>
<BaseModal v-if="intent" :title="integration?'Conferir partidas contábeis':'Confirmar escrituração de serviços'" wide @close="!busy&&(intent=null)"><p>{{intent.items.length}} documento(s) · competência {{period}}</p>
<label class="service-book-date" v-if="!integration&&intent.items.some(r=>!r.document_id)">Data de escrituração<DateInput v-model="intent.body.posting_date" required/></label>
<label v-if="!integration">Observação da escrituração<input v-model.trim="intent.body.reason" maxlength="1000" :required="extraConfirmations"></label>
<ul v-if="!integration"><li v-for="r in intent.items" :key="r.ref">{{r.number||'Evento'}} · {{r.partner}} · {{format(r.service?.declared?.gross)}} {{r.problem}}</li></ul>
<div v-for="p in intent.preview||[]" :key="p.document_id"><strong>Documento #{{p.document_id}} · {{stateName(p.result)}}</strong><p>{{p.reason||p.financial_pending}}</p><table v-if="p.lines"><thead><tr><th>Conta</th><th>Débito</th><th>Crédito</th></tr></thead><tbody><tr v-for="(l,i) in p.lines" :key="i"><td>{{l.account_id}}</td><td>{{format(l.debit)}}</td><td>{{format(l.credit)}}</td></tr></tbody></table></div>
<p v-if="error" class="message error">{{error}}</p><template #footer><button class="button" @click="intent=null">Voltar</button><button class="button primary" :disabled="busy||(integration&&!intent.preview.some(p=>p.result==='ready'))||(!integration&&(!intent.body.posting_date||(extraConfirmations&&!intent.body.reason)))" @click="confirm">{{integration?'Contabilizar':'Confirmar escrituração'}}</button></template></BaseModal>
<BaseModal v-if="journal" title="Lançamento contábil vinculado" @close="journal=null"><h3>#{{journal.number}} · {{journal.date}}</h3><p>{{journal.history}}</p><table><thead><tr><th>Conta</th><th>Débito</th><th>Crédito</th></tr></thead><tbody><tr v-for="l in journal.lines" :key="l.position"><td>{{l.account_name||l.account_id}}</td><td>{{money(l.debit_cents)}}</td><td>{{money(l.credit_cents)}}</td></tr></tbody></table></BaseModal>
<ManualServiceDocument v-if="documentForm" :direction="documentForm.direction" :period="documentForm.period" :targets="documentForm.targets"
 :document="documentForm.row" @close="closeManual" @saved="savedManual"/>
<DocumentPreview v-if="auxiliary" v-bind="auxiliary" model="NFSE" @close="auxiliary=null"/>
<ServiceProfileEditor v-if="profile" :targets="targets" @close="profile=false" @saved="profile=false;load()"/>
</div></template>
<style scoped>.book-panel{padding:1.15rem;margin:1rem 0}.book-actions,.book-panel .actions{margin:1rem 0;display:flex;align-items:end;gap:.6rem;flex-wrap:wrap}.book-panel h2{margin:0 0 .8rem}.service-books table{width:100%}.service-books td{vertical-align:top}.service-books h3{margin:1rem 0 .4rem}
.service-filters{display:flex;gap:12px;flex-wrap:wrap;align-items:end;margin-bottom:12px}
.service-filters label{min-width:142px;margin:0}.service-search{flex:1}
.service-advanced{flex-basis:100%;padding:4px 0}.service-advanced summary,.book-panel>summary{cursor:pointer;font-weight:600}
.service-advanced .service-filters{margin-top:10px}
.service-row-actions{display:flex;gap:4px;align-items:center;white-space:nowrap}
.service-books td small{display:block;color:var(--muted)}
.service-detail-section{padding:12px 0}
.service-book-date{max-width:240px}
</style>
