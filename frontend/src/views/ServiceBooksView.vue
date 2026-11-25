<script setup>
import {ref,computed,watch,onUnmounted} from 'vue';
import BaseModal from '../components/BaseModal.vue';
import SectionTabs from '../components/SectionTabs.vue';
import ServiceProfileEditor from '../components/ServiceProfileEditor.vue';
import {state,company,api,scope,can} from '../lib/workspace';
import {money} from '../lib/format';
const props=defineProps({integration:Boolean});
const tab=ref('outgoing'),target=ref(''),partner=ref(''),municipality=ref(''),situation=ref(''),retention=ref('');
const period=ref(state.period),day=ref(state.period+'-01');
const rows=ref([]),targets=ref([]),selected=ref([]),detail=ref(null),profile=ref(false),results=ref([]),intent=ref(null),report=ref(null);
const journal=ref(null),busy=ref(false),error=ref(''),reportKind=ref('provided'),reason=ref(''),chosen=ref(''),field=ref('base'),amount=ref('');
let generation=0;
const tabs=[{id:'outgoing',label:'Prestados'},{id:'incoming',label:'Tomados'},{id:'review',label:'Pendências de vínculo'}];
const statuses={received:'Recebida',event_review:'Evento a conferir',cancelled:'Cancelada',substituted:'Substituída',unlinked_event:'Evento sem nota',
  pending:'Pendente',reviewed:'Revisada',booked:'Escriturada',integrated:'Contabilizada',reversed:'Estornada',ready:'Pronto',ignored:'Já processado',review:'Revisar'};
const labels={gross:'Valor bruto',discount_conditional:'Desconto condicionado',discount_unconditional:'Desconto incondicionado',deductions:'Deduções',base:'Base do ISS',
  rate:'Alíquota aplicada (%)',dps_rate:'Alíquota na DPS (%)',iss:'ISS',iss_withheld:'ISS retido',inss:'INSS retido',irrf:'IRRF retido',csll:'CSLL retida',
  pis:'PIS retido',cofins:'Cofins retida',total_withheld:'Total retido',net:'Valor líquido'};
const reviewTarget=ref('');
const retFields=['iss_withheld','inss','irrf','csll','pis','cofins'];
const filters=computed(()=>({direction:tab.value,target:target.value,partner:partner.value,municipality:municipality.value,situation:situation.value,retention:retention.value}));
const query=computed(()=>new URLSearchParams({period:period.value,...filters.value}).toString());
const title=computed(()=>props.integration?'Integração contábil de serviços':'Escrituração de serviços');
const format=(v,k)=>v==null?'Ausente':k==='rate'||k==='dps_rate'?String(v).replace('.',','):money(Math.round(Number(v)*100));
const statusesOf=r=>[statuses[r.situation],statuses[r.booking]||'Recebida',statuses[r.accounting]];
const eligible=r=>props.integration?r.booking==='booked'&&!r.problem:!r.problem&&r.booking!=='booked';
const selectAll=computed({get:()=>rows.value.some(eligible)&&rows.value.filter(eligible).every(r=>selected.value.includes(r.ref)),
  set:v=>{selected.value=v?rows.value.filter(eligible).map(r=>r.ref):[];}});
const reportQuery=computed(()=>new URLSearchParams({period:period.value,...filters.value,direction:reportKind.value==='provided'?'outgoing':reportKind.value==='taken'?'incoming':tab.value==='review'?'':tab.value}).toString());
const reportUrl=format=>'/api'+scope('/service-books/reports/'+reportKind.value+'?'+reportQuery.value+'&format='+format);
const sourceUrl=(id,fmt)=>'/api'+scope('/service-books/sources/'+id+'/'+fmt);
async function load(){const g=++generation;busy.value=true;error.value='';selected.value=[];detail.value=null;intent.value=null;report.value=null;journal.value=null;
 try{const r=await api(scope('/service-books?'+query.value));if(g===generation){rows.value=r.rows;targets.value=r.establishments;}}
 catch(e){if(g===generation){error.value=e.message;rows.value=[];}}finally{if(g===generation)busy.value=false;}}
watch(()=>[state.companyId,state.period,state.session?.user?.id],()=>{++generation;period.value=state.period;day.value=period.value+'-01';target.value='';profile.value=false;results.value=[];},{flush:'sync'});
watch(()=>[query.value,state.companyId,state.tab],()=>{results.value=[];load();},{immediate:true});
watch(tab,v=>{reportKind.value=v==='outgoing'?'provided':v==='incoming'?'taken':'pending';});
onUnmounted(()=>{generation++;});
async function showReport(r){
 const match=rows.value.find(x=>r.document_id?x.document_id===r.document_id:x.ref===r.ref);
 if(match){show(match);return;}
 if(r.document_id){try{show(await api(scope('/service-books/record/'+r.document_id)));}catch(e){error.value=e.message;}}
}
watch(()=>[state.serviceDocument?.id,state.companyId],async()=>{
 const link=state.serviceDocument;
 if(!link||link.companyId!==state.companyId||props.integration)return;
 state.serviceDocument=null;
 tab.value=link.direction||'outgoing';period.value=link.period||state.period;
 await load();
 if(link.companyId===state.companyId)await showReport({document_id:link.id});
},{immediate:true});
watch(()=>[state.receptionServices,state.tab],async()=>{
 const link=state.receptionServices;
 if(!link||props.integration||state.tab!=='service-books'||link.companyId!==state.companyId||link.uid!==state.session.user.id)return;
 state.receptionServices=null;
 tab.value=link.rows[0]?.direction||'review';period.value=link.period;
 await load();
 if(link.companyId!==state.companyId)return;
 day.value=link.day;results.value=link.pending.map(r=>({number:r.nsu,result:'review',reason:r.reason}));await prepare(link.rows);
},{immediate:true});
watch(period,v=>{day.value=v+'-01';});
function show(r){if(!r)return;detail.value=r;reviewTarget.value=r.target||'';reason.value='';chosen.value=r.sources?.[0]?.sha256||'';amount.value='';}
async function run(path,body){const g=generation;busy.value=true;error.value='';
 try{const r=await api(scope('/service-books/'+path),{method:'POST',body});return g===generation?r:null;}
 catch(e){if(g===generation)error.value=e.message;return null;}finally{if(g===generation)busy.value=false;}}
async function prepare(items,all=false){
 if(!items.length)return;
 const selection=Object.fromEntries(items.map(r=>[r.ref,r.revision]));
 const body={period:period.value,posting_date:day.value,...(all?{filters:filters.value,reviewed:selection}:{selection})};
 if(props.integration){const docs=items.map(r=>r.document_id);const p=await run('accounting/preview',{period:period.value,documents:docs});
  if(!p)return;intent.value={items,preview:p.results,body:{period:period.value,documents:docs,fingerprints:Object.fromEntries(p.results.filter(x=>x.fingerprint).map(x=>[x.document_id,x.fingerprint]))}};
 }else intent.value={items,body};
 detail.value=null;
}
async function confirm(){const r=await run(props.integration?'accounting/confirm':'confirm',intent.value.body);if(r){await load();results.value=r.results;}}
async function apply(path,extra){const r=await run(path,{period:period.value,ref:detail.value.ref,document_id:detail.value.document_id,version:detail.value.version,
 revision:detail.value.revision,reason:reason.value,...extra});if(r)await load();}
async function getReport(){const g=generation;try{const r=await api(scope('/service-books/reports/'+reportKind.value+'?'+reportQuery.value));if(g===generation)report.value=r;}catch(e){if(g===generation)error.value=e.message;}}
async function getJournal(id){const g=generation;try{const r=await api(scope('/service-books/journals/'+id));if(g===generation)journal.value=r;}catch(e){if(g===generation)error.value=e.message;}}
const stateName=s=>statuses[s]||s;
</script>
<template><div class="view service-books">
<header class="view-heading"><div><div class="eyebrow">{{company?.code}} · {{company?.name}}</div><h1>{{title}}</h1></div>
<div class="actions"><button class="button" @click="load" :disabled="busy">Atualizar</button><button v-if="can('fiscal.parameters','edit')" class="button" @click="profile=true">Perfis por vigência</button></div></header>
<SectionTabs id="service-book" label="Operação de serviços" v-model="tab" :tabs="tabs"/>
<section class="panel book-panel"><div class="form-grid">
<label>Competência<input type="month" v-model="period"/></label><label>Estabelecimento<select v-model="target"><option value="">Todos</option><option v-for="t in targets" :key="t">{{t}}</option></select></label>
<label>Contraparte<input v-model="partner" placeholder="Nome, CPF ou CNPJ"/></label><label>Município de incidência<input v-model="municipality" placeholder="Código IBGE"/></label>
<label>Situação da nota<select v-model="situation"><option value="">Todas</option><option v-for="s in ['received','cancelled','substituted','event_review','unlinked_event']" :key="s" :value="s">{{statuses[s]}}</option></select></label>
<label>Retenção<select v-model="retention"><option value="">Todas</option><option v-for="k in retFields" :key="k" :value="k">{{labels[k]}}</option></select></label></div>
<div class="actions book-actions"><label v-if="!integration">Data de escrituração<input type="date" v-model="day"/></label>
<button class="button primary" v-if="can(integration?'accounting.journals':'fiscal.documents',integration?'create':'book')" :disabled="busy||!selected.length" @click="prepare(rows.filter(r=>selected.includes(r.ref)))">{{integration?'Prévia contábil':'Escriturar selecionados'}} ({{selected.length}})</button>
<button v-if="!integration&&tab!=='review'&&can('fiscal.documents','book')" class="button" :disabled="busy||!rows.length" @click="prepare(rows,true)">Escriturar por competência</button></div>
<p v-if="error" class="message error" role="alert">{{error}}</p>
<div class="table-scroll"><table><thead><tr><th><input type="checkbox" aria-label="Selecionar aptas" v-model="selectAll"/></th><th>Nota</th><th>Contraparte</th><th>Bruto</th><th>ISS retido</th><th>Situação da nota</th><th>Escrituração</th><th>Contábil</th><th></th></tr></thead>
<tbody><tr v-for="r in rows" :key="r.ref"><td><input type="checkbox" v-model="selected" :value="r.ref" :disabled="!eligible(r)" :aria-label="'Selecionar '+r.number"/></td>
<td>{{r.number||'Evento'}}</td><td>{{r.partner||'A identificar'}}</td><td>{{format(r.service?.declared?.gross)}}</td><td>{{r.service?.iss_mode==='1'?'Não aplicável':format(r.service?.declared?.iss_withheld)}}</td>
<td v-for="(s,i) in statusesOf(r)" :key="i">{{s}}</td><td><button class="button small" @click="show(r)">Conferir</button></td></tr></tbody></table></div>
<p v-if="!rows.length&&!busy">Nenhum documento nos filtros selecionados.</p>
<ul v-if="results.length" aria-label="Resultado por documento"><li v-for="(r,i) in results" :key="i">{{r.number||r.document_id}} · {{stateName(r.result)}} {{r.reason||''}}</li></ul></section>
<section v-if="can('fiscal.reports','read')" class="panel book-panel"><h2>Relatórios de serviços</h2><div class="actions">
<select v-model="reportKind" aria-label="Relatório"><option value="provided">Prestados</option><option value="taken">Tomados</option><option value="retentions">Retenções</option><option value="pending">Pendências</option><option v-if="can('accounting.journals','read')" value="reconciliation">Fiscal × contábil</option></select>
<button class="button" @click="getReport">Conferir relatório</button><template v-if="can('fiscal.reports','export')"><a v-for="fmt in ['csv','xlsx','pdf']" :key="fmt" class="button small" :href="reportUrl(fmt)">{{fmt.toUpperCase()}}</a></template></div>
<div v-if="report" class="table-scroll"><h3>{{report.title}}</h3><table><thead><tr><th>Documento</th><th>Contraparte</th><th>Fiscal</th><template v-if="reportKind==='retentions'"><th v-for="k in retFields" :key="k">{{labels[k]}}</th></template><th v-if="reportKind==='reconciliation'">Contábil</th><th>Conferência</th></tr></thead><tbody><tr v-for="(r,i) in report.rows" :key="i"><td><button class="button small" @click="showReport(r)">{{r.document||'Evento'}}</button></td><td>{{r.partner_name}}</td><td>{{r.total_cents==null?'Ausente':money(r.total_cents)}}</td><template v-if="reportKind==='retentions'"><td v-for="k in retFields" :key="k">{{r[k+'_cents']==null?'—':money(r[k+'_cents'])}}</td></template><td v-if="reportKind==='reconciliation'"><button v-if="r.lancamento" class="button small" @click="getJournal(r.lancamento)">#{{r.lancamento}} · {{money(r.contabil_cents)}}</button><span v-else>Pendente</span></td><td>{{reportKind==='reconciliation'?'Diferença '+(r.diferenca_cents==null?'pendente':money(r.diferenca_cents)):r.pendencia||r.movimento}}</td></tr></tbody></table><strong>Total fiscal {{report.totals.total_cents==null?'Ausente':money(report.totals.total_cents)}}</strong></div></section>
<BaseModal v-if="detail" wide :title="'Conferência · NFS-e '+(detail.number||'sem número')" @close="detail=null"><p class="mono wrap-anywhere">{{detail.access_key}}</p>
<p>{{detail.issuer?.name}} {{detail.issuer?.tax_id}} → {{detail.recipient?.name}} {{detail.recipient?.tax_id}}</p><p>{{detail.service?.service_code}} {{detail.service?.description}} · Município {{detail.service?.municipality||'ausente'}} {{detail.service?.municipality_name}}</p><p>Emissão {{detail.issue_date||'ausente'}} · Competência declarada {{detail.declared_competence||'ausente'}} · Responsável pelo ISS retido {{detail.service?.iss_responsible||'ausente'}}</p>
<div v-if="detail.direction==='review'&&detail.situation!=='unlinked_event'&&can('fiscal.documents','edit')" class="actions"><label>Estabelecimento da operação<select v-model="reviewTarget"><option value="">Selecione</option><option v-for="t in targets" :key="t">{{t}}</option></select></label><label>Justificativa do vínculo<input v-model="reason"/></label><button class="button" :disabled="busy||!reviewTarget||!reason" @click="apply('classify',{target:reviewTarget})">Conferir vínculo pelo documento</button></div><p v-if="detail.financial_pending">{{detail.financial_pending}}</p><p v-if="detail.assisted_pending" class="message warning">{{detail.assisted_pending}}</p><p v-if="detail.problem" class="message warning">{{detail.problem}}</p><table><thead><tr><th>Campo</th><th>Declarado no XML</th><th>Escriturado</th><th>Justificativa</th></tr></thead><tbody><tr v-for="(label,k) in labels" :key="k"><td>{{label}}</td><td>{{(detail.service?.not_applicable?.includes(k)||k==='iss_withheld'&&detail.service?.iss_mode==='1')?'Não aplicável':format(detail.service?.declared?.[k],k)}}</td><td>{{detail.fiscal_values?.[k==='gross'?'accounting':k]!=null?format(detail.fiscal_values[k==='gross'?'accounting':k]):'—'}}</td><td>{{detail.service?.adjustments?.[k==='gross'?'accounting':k]?.reason||''}}</td></tr></tbody></table>
<h3>Origens e eventos</h3><p v-if="detail.number">O PDF de conferência é gerado a partir do XML. A API nacional de geração do DANFSe está suspensa.</p><div v-for="s in detail.sources" :key="s.source_id" class="actions"><span>{{s.channel}} · {{s.reference}}</span><template v-if="can('fiscal.documents','export')"><a :href="sourceUrl(s.source_id,'xml')">XML</a><a v-if="detail.number" target="_blank" rel="noopener" :href="sourceUrl(s.source_id,'pdf')">DANFSe de conferência</a></template></div>
<p v-if="!detail.number">DANFSe indisponível para evento ou documento sem identificação completa.</p>
<p v-for="e in detail.events" :key="e.source_id">{{stateName(e.event_kind)}} · {{e.event_date||''}} {{e.replacement?' · Substituta '+e.replacement:''}}</p>
<p v-if="detail.document_id">Registro fiscal #{{detail.document_id}} · {{stateName(detail.booking)}} <button class="button small" v-if="detail.journal_id&&can('accounting.journals','read')" @click="getJournal(detail.journal_id)">Lançamento #{{detail.journal_id}}</button></p>
<label v-if="detail.document_id||detail.versions?.length>1">Justificativa da revisão<input v-model="reason"/></label>
<div v-if="detail.versions?.length>1&&!detail.document_id" class="actions"><select v-model="chosen"><option v-for="v in detail.versions" :key="v">{{v}}</option></select><button class="button" :disabled="!reason||busy" @click="apply('versions',{sha256:chosen})">Selecionar versão</button></div>
<div v-if="detail.document_id&&!detail.journal_id&&can('fiscal.documents','edit')" class="actions"><select v-model="field"><option value="base">Base</option><option value="iss">ISS</option><option value="iss_withheld">ISS retido</option><option value="accounting">Valor contábil</option></select><input type="number" step=".01" min="0" v-model="amount" aria-label="Valor ajustado"/><button class="button" :disabled="!reason||amount===''||busy" @click="apply('adjust',{field,value:String(amount)})">Registrar ajuste</button></div>
<div v-if="detail.booking==='booked'&&['cancelled','substituted'].includes(detail.situation)&&!detail.correction?.date" class="actions"><label>Data da correção<input type="date" v-model="day"/></label><button class="button" :disabled="busy||!reason" @click="apply('correct',{date:day})">Corrigir escrituração e estornar lançamento vinculado</button></div>
<p v-if="detail.correction?.date">Correção registrada em {{detail.correction.date}} · {{detail.correction.reason}}</p><p v-if="error" class="message error">{{error}}</p>
<template #footer><button class="button" @click="detail=null">Fechar</button><button class="button primary" v-if="eligible(detail)&&can(integration?'accounting.journals':'fiscal.documents',integration?'create':'book')" :disabled="busy" @click="prepare([detail])">{{integration?'Prévia contábil':'Escriturar'}}</button></template></BaseModal>
<BaseModal v-if="intent" :title="integration?'Conferir partidas contábeis':'Confirmar escrituração de serviços'" wide @close="!busy&&(intent=null)"><p>{{intent.items.length}} documento(s) · competência {{period}}</p>
<ul v-if="!integration"><li v-for="r in intent.items" :key="r.ref">{{r.number||'Evento'}} · {{r.partner}} · {{format(r.service?.declared?.gross)}} {{r.problem}}</li></ul>
<div v-for="p in intent.preview||[]" :key="p.document_id"><strong>Documento #{{p.document_id}} · {{stateName(p.result)}}</strong><p>{{p.reason||p.financial_pending}}</p><table v-if="p.lines"><thead><tr><th>Conta</th><th>Débito</th><th>Crédito</th></tr></thead><tbody><tr v-for="(l,i) in p.lines" :key="i"><td>{{l.account_id}}</td><td>{{format(l.debit)}}</td><td>{{format(l.credit)}}</td></tr></tbody></table></div>
<p v-if="error" class="message error">{{error}}</p><template #footer><button class="button" @click="intent=null">Voltar</button><button class="button primary" :disabled="busy||(integration&&!intent.preview.some(p=>p.result==='ready'))" @click="confirm">{{integration?'Contabilizar':'Confirmar escrituração'}}</button></template></BaseModal>
<BaseModal v-if="journal" title="Lançamento contábil vinculado" @close="journal=null"><h3>#{{journal.number}} · {{journal.date}}</h3><p>{{journal.history}}</p><table><thead><tr><th>Conta</th><th>Débito</th><th>Crédito</th></tr></thead><tbody><tr v-for="l in journal.lines" :key="l.position"><td>{{l.account_name||l.account_id}}</td><td>{{money(l.debit_cents)}}</td><td>{{money(l.credit_cents)}}</td></tr></tbody></table></BaseModal>
<ServiceProfileEditor v-if="profile" :targets="targets" @close="profile=false" @saved="profile=false;load()"/>
</div></template>
<style scoped>.book-panel{padding:1.15rem;margin:1rem 0}.book-actions,.book-panel .actions{margin:1rem 0;display:flex;align-items:end;gap:.6rem;flex-wrap:wrap}.book-panel h2{margin:0 0 .8rem}.service-books table{width:100%}.service-books td{vertical-align:top}.service-books h3{margin:1rem 0 .4rem}</style>
