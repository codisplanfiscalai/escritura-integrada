<script setup>
import {ref,computed,watch,onActivated,onDeactivated} from 'vue';
import {state,api,scope,can} from '../lib/workspace';
import SpedGeneratorView from './SpedGeneratorView.vue';
const props=defineProps({area:{type:String,default:'fiscal'}});
const accounting=computed(()=>props.area==='accounting');
const choices=computed(()=>accounting.value?[['ecd','ECD'],['ecf','ECF']]:[['efd_icms_ipi','EFD ICMS/IPI'],['efd_contribuicoes','PIS/Cofins']]);
const selected=ref(choices.value[0][0]),catalog=ref(null),error=ref(''),busy=ref(false),nativeImport=ref(''),imports=ref([]),includeFiscalTrace=ref(false),includeOpeningTrace=ref(false);let generation=0,active=true;
const ecfStart=ref(''),ecfEnd=ref(''),ecfSituation=ref(''),ecfEvent=ref(''),ecfRevision=ref(''),ecfSheet=ref(''),ecfCode=ref(''),ecfResult=ref(null),ecfBusy=ref(false);let ecfRequest=0;
const ecfQuery=computed(()=>{
 if(!ecfStart.value||!ecfEnd.value||!ecfSituation.value||!ecfRevision.value||!ecfSheet.value||(ecfSituation.value!=='0'&&!ecfEvent.value))return '';
 const q=new URLSearchParams({start:ecfStart.value,end:ecfEnd.value,situation:ecfSituation.value,revision_id:ecfRevision.value,sheet:ecfSheet.value});
 if(ecfSituation.value!=='0')q.set('event_date',ecfEvent.value);
 if(ecfCode.value)q.set('code',ecfCode.value);
 return '/sped/ecf-reference-rows?'+q.toString();
});
function clearEcf(){ecfRequest++;ecfResult.value=null;ecfBusy.value=false;error.value='';}
function resetEcf(){clearEcf();const year=state.period.slice(0,4);ecfStart.value=year+'-01-01';ecfEnd.value=year+'-12-31';ecfSituation.value='';ecfEvent.value='';ecfRevision.value='';ecfSheet.value='';ecfCode.value='';}
watch(ecfQuery,clearEcf);
async function reviewEcf(){
 const q=ecfQuery.value;if(!q||ecfBusy.value||selected.value!=='ecf')return;
 const g=++ecfRequest,c=current();ecfBusy.value=true;error.value='';ecfResult.value=null;
 try{const r=await api(q);if(g===ecfRequest&&active&&c===current()&&q===ecfQuery.value&&selected.value==='ecf')ecfResult.value=r;}
 catch(e){if(g===ecfRequest&&c===current())error.value=e.message;}
 finally{if(g===ecfRequest)ecfBusy.value=false;}
}
const entry=computed(()=>catalog.value?.obligations?.find(x=>x.id===selected.value));
const current=()=>JSON.stringify([state.companyId,state.period,state.session?.user?.id,state.module,props.area]);
function reset(){generation++;error.value='';imports.value=[];nativeImport.value='';includeFiscalTrace.value=false;includeOpeningTrace.value=false;busy.value=false;resetEcf();}
watch(current,()=>{reset();load();},{immediate:true});
watch(selected,clearEcf);
watch(()=>props.area,()=>{selected.value=choices.value[0][0];});
async function load(){const g=generation,c=current();try{const result=await api('/sped/obligations');if(g===generation&&active&&c===current())catalog.value=result;
 if(!accounting.value&&state.companyId&&can('fiscal.imports','read')){const rows=await api(scope('/imports'));if(g===generation&&active&&c===current())imports.value=rows.filter(x=>x.period===state.period&&/\.(txt|sped|efd)$/i.test(x.filename));}
 }catch(e){if(g===generation)error.value=e.message;}}
function download(result){const binary=atob(result.content_base64),bytes=Uint8Array.from(binary,c=>c.charCodeAt(0));const url=URL.createObjectURL(new Blob([bytes],{type:'text/plain'}));const a=document.createElement('a');a.href=url;a.download=result.filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
async function native(){if(busy.value||!nativeImport.value||!can('fiscal.documents','export')||!can('fiscal.imports','export'))return;const g=generation,c=current();busy.value=true;error.value='';
 try{const r=await api(scope('/sped-generator/consolidation-export'),{method:'POST',body:{period:state.period,import_id:Number(nativeImport.value),consolidate_nfce:false,segment_on_gap:true}});if(g===generation&&active&&c===current()&&can('fiscal.documents','export')&&can('fiscal.imports','export'))download(r);}catch(e){if(g===generation)error.value=e.message;}finally{if(g===generation)busy.value=false;}}
const evidenceUrl=computed(()=>selected.value==='ecd'?'/api'+scope('/sped-generator/accounting-snapshot?start='+state.period.slice(0,4)+'-01-01&end='+state.period.slice(0,4)+'-12-31'+(includeFiscalTrace.value&&can('fiscal.documents','read')?'&include_fiscal_trace=true':'')+(includeOpeningTrace.value?'&include_opening_trace=true':'')):selected.value==='efd_contribuicoes'?'/api'+scope('/sped-generator/contributions-snapshot?period='+state.period):'');
const exportAllowed=computed(()=>can(accounting.value?'accounting.journals':'fiscal.documents','export'));
onActivated(()=>{active=true;load();});onDeactivated(()=>{active=false;reset();});
</script>
<template><div class="view sped-workspace"><header class="view-heading"><div><h1>SPED</h1><p>{{accounting?'Escriturações contábeis':'Escriturações fiscais'}} da empresa e exercício ativos.</p></div></header>
<div class="tabs" role="tablist" aria-label="Escriturações SPED"><button v-for="[id,label] in choices" :key="id" role="tab" :aria-selected="selected===id" :class="{active:selected===id}" @click="selected=id">{{label}}</button></div>
<p v-if="error" role="alert" class="message error">{{error}}</p>
<template v-if="selected==='efd_icms_ipi'"><section class="panel"><h2>EFD ICMS/IPI importada</h2><p>Exportação integral do arquivo EFD 020 previamente importado, preservando os registros originais. NFS-e municipal não é inserida como NF-e ou CT-e neste arquivo.</p><label>Arquivo da competência<select v-model="nativeImport"><option value="">Selecione uma EFD importada</option><option v-for="item in imports" :key="item.id" :value="item.id">{{item.filename}}</option></select></label><button class="button" @click="native" :disabled="busy||!nativeImport||!exportAllowed||!can('fiscal.imports','export')">Exportar EFD original</button></section><SpedGeneratorView embedded/></template>
<section v-else class="panel"><h2>{{entry?.name||selected.toUpperCase()}}</h2><p>{{entry?.import_coverage}}</p><p class="message warning">Gerador integral ainda não disponível. Os arquivos preparatórios reúnem dados para revisão; não são arquivos ECD, ECF ou EFD-Contribuições para entrega.</p><label class="opening-option" v-if="selected==='ecd'&&exportAllowed&&can('fiscal.documents','read')"><input type="checkbox" v-model="includeFiscalTrace">Incluir vínculos históricos de contabilização fiscal (incluindo estornos)</label><label class="opening-option" v-if="selected==='ecd'&&exportAllowed"><input type="checkbox" v-model="includeOpeningTrace">Incluir conferência de abertura (saldos observados, importações e estornos; sem atestar saldo ECD)</label><a v-if="evidenceUrl&&exportAllowed" class="button" :href="evidenceUrl">Exportar dados preparatórios</a><p v-if="selected==='efd_contribuicoes'">Serviços possuem tratamento próprio no bloco A, conforme o regime e a operação. Não são incluídos no bloco C da EFD ICMS/IPI.</p><template v-if="selected==='ecf'"><p>A ECF depende do regime, recuperação contábil, plano referencial e apuração IRPJ/CSLL. O sistema não substitui esses dados por zeros.</p>
<h3>Consulta do plano referencial oficial por vigência</h3>
<p>Referência conferida: leiaute 12, ano normal de 2025 e situações especiais de 2026. A consulta não vincula contas da empresa nem gera a ECF.</p>
<div class="ecf-fields">
<label>Início<input type="date" v-model="ecfStart"></label><label>Fim<input type="date" v-model="ecfEnd"></label>
<label>Situação (0000.SIT_ESPECIAL)<select v-model="ecfSituation"><option value="">Informe a situação</option><option value="0">0 – Normal</option><option v-for="n in 9" :key="n" :value="String(n)">Código {{n}}</option></select></label>
<label v-if="ecfSituation&&ecfSituation!=='0'">Data do evento<input type="date" v-model="ecfEvent"></label>
<label>Revisão<select v-model="ecfRevision"><option value="">Selecione uma revisão</option><option value="ecf12-tables-2026-09-24">Leiaute 12 – 24/09/2026</option></select></label>
<label>Plano<select v-model="ecfSheet"><option value="">Selecione uma aba</option><option value="L100B">L100B – Balanço patrimonial</option><option value="L300B">L300B – Resultado</option></select></label>
<label>Código exato (opcional)<input v-model="ecfCode" maxlength="100" placeholder="Código na tabela oficial"></label>
</div>
<button class="button" @click="reviewEcf" :disabled="!ecfQuery||ecfBusy">{{ecfBusy?'Consultando…':'Conferir vigência'}}</button>
<div v-if="ecfResult" aria-live="polite">
<p v-if="ecfResult.status==='reviewed_reference_rows'">Cobrem todo o período: {{ecfResult.summary.covers_interval||0}} · Cobertura parcial: {{ecfResult.summary.partial_interval||0}} · Fora do período: {{ecfResult.summary.outside||0}} · Inválidas: {{ecfResult.summary.invalid||0}}.</p>
<ul><li v-for="w in [...(ecfResult.manifest_selection?.warnings||[]).filter(w=>!['ROW_EFFECTIVITY_NOT_SELECTED','ARCHIVE_NOT_BUNDLED'].includes(w.code)),...(ecfResult.warnings||[])]" :key="w.code">{{w.message}}</li></ul>
<div v-if="ecfResult.rows?.length" class="ecf-table"><table><thead><tr><th>Código</th><th>Descrição</th><th>Início</th><th>Fim</th><th>Vigência no período</th></tr></thead><tbody><tr v-for="row in ecfResult.rows.filter(r=>r.interval_status!=='outside'||ecfCode).slice(0,20)" :key="row.source_row"><td>{{row.code}}</td><td>{{row.source_cells[1]}}</td><td>{{row.valid_from}}</td><td>{{row.valid_until}}</td><td>{{({covers_interval:'Integral',partial_interval:'Parcial',outside:'Fora',invalid:'Revisar'})[row.interval_status]}}</td></tr></tbody></table></div>
<p v-if="ecfResult.rows?.length>20">A prévia exibe até 20 linhas; o JSON contém toda a consulta.</p>
<a class="button" :href="'/api'+ecfQuery">Exportar revisão em JSON</a>
</div></template><h3>Etapas necessárias para geração integral</h3><ul><li v-for="pending in entry?.pending||[]" :key="pending">{{pending}}</li></ul><p>Referência: {{entry?.reference?.manual_revision}} · {{entry?.reference?.period_scope}}</p></section>
</div></template>
<style scoped>.sped-workspace>.panel{padding:20px;margin:16px 0}.sped-workspace p{margin:12px 0;line-height:1.6}.tabs{display:flex;gap:8px;margin-bottom:16px}.tabs button{padding:10px;border:1px solid var(--line);background:var(--panel);border-radius:6px}.tabs .active{font-weight:700}.sped-workspace label{display:flex;gap:12px;margin:12px 0}.sped-workspace label.opening-option{flex-direction:row;align-items:center;gap:8px}.opening-option input{width:auto;min-width:16px;flex:none;margin:0}.sped-workspace li{margin:8px 0}.ecf-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:8px}.ecf-fields label{display:grid;gap:4px}.ecf-table{overflow:auto;margin:12px 0}.ecf-table td,.ecf-table th{text-align:left;padding:6px 10px;white-space:normal}</style>
