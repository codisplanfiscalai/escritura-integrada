import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {parse,compileScript} from '@vue/compiler-sfc';
import {createRenderer,reactive,nextTick} from 'vue';
const require=createRequire(import.meta.url),vueUrl=pathToFileURL(require.resolve('vue/dist/vue.runtime.esm-bundler.js')).href;
let counter=0;
async function setup(area="fiscal"){
 const calls=[],pending=[],state=reactive({companyId:1,period:'2026-11',module:area,session:{user:{id:7}},allowed:true,fiscalRead:true});
 const key='__spedWorkspaceTest'+(++counter);
 globalThis[key]={state,api:(path,options)=>{calls.push({path,options});return new Promise((resolve,reject)=>pending.push({resolve,reject}));},scope:p=>'/companies/'+state.companyId+p,can:(routine)=>state.allowed&&(routine!=='fiscal.documents'||state.fiscalRead)};
 const mock=`data:text/javascript;base64,${Buffer.from(`export const {state,api,scope,can}=globalThis.${key};`).toString('base64')}`;
 const source=await readFile(new URL('../src/views/SpedWorkspaceView.vue',import.meta.url),'utf8');
 const code=compileScript(parse(source).descriptor,{id:key}).content.replace(/from ['"]vue['"]/g,`from '${vueUrl}'`).replace(/from ['"]\.\.\/lib\/workspace['"]/g,`from '${mock}'`).replace(/import SpedGeneratorView from '[^']+';/,'const SpedGeneratorView={};');
 const component=(await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`)).default;
 let view;const original=component.setup;component.setup=(p,c)=>{view=original(p,c);return ()=>null;};
 const renderer=createRenderer({createComment:()=>({}),insert:()=>{},remove:()=>{},parentNode:()=>null,nextSibling:()=>null}),app=renderer.createApp(component,{area});app.mount({});
 pending.shift().resolve({obligations:[]});await nextTick();await nextTick();if(area==='fiscal'){pending.shift().resolve([{id:9,filename:'origem.efd',period:'2026-11'}]);await nextTick();await nextTick();}
 return {calls,pending,state,get v(){return view;},close(){app.unmount();delete globalThis[key];}};
}
test('exportação da EFD original é explícita, sem consolidar, e não entrega resposta após revogação',async()=>{
 const f=await setup();try{
  assert.equal(f.calls.filter(c=>c.options?.method==='POST').length,0);
  f.v.nativeImport.value='9';const task=f.v.native();await f.v.native();
  assert.deepEqual(f.calls.at(-1).options.body,{period:'2026-11',import_id:9,consolidate_nfce:false,segment_on_gap:true});
  assert.equal(f.calls.filter(c=>c.options?.method==='POST').length,1);
  f.state.allowed=false;f.pending.shift().resolve({content_base64:'',filename:'origem.efd'});await task;
  // No DOM/download implementation: a download after revocation would fail and
  // populate the error. Permission loss must discard the result entirely.
  assert.equal(f.v.error.value,'');assert.equal(f.v.busy.value,false);
 }finally{f.close();}
});
test('troca de empresa descarta exportação antiga e limpa a seleção de arquivo',async()=>{
 const f=await setup();try{
  f.v.nativeImport.value='9';const task=f.v.native(),old=f.pending.shift();f.state.companyId=2;await nextTick();await nextTick();
  old.resolve({content_base64:'',filename:'empresa-anterior.efd'});await task;
  assert.equal(f.v.nativeImport.value,'');assert.equal(f.v.error.value,'');assert.equal(f.v.busy.value,false);
 }finally{f.close();}
});

test('ECD inclui histórico fiscal apenas por escolha e permissão; troca de empresa restaura padrão',async()=>{
 const f=await setup('accounting');try{
  assert.equal(f.v.selected.value,'ecd');
  assert.equal(f.v.evidenceUrl.value,'/api/companies/1/sped-generator/accounting-snapshot?start=2026-01-01&end=2026-12-31');
  f.v.includeFiscalTrace.value=true;
  assert.match(f.v.evidenceUrl.value,/&include_fiscal_trace=true$/);
  f.state.fiscalRead=false;
  assert.doesNotMatch(f.v.evidenceUrl.value,/include_fiscal_trace/);
  f.state.fiscalRead=true;
  f.state.companyId=2;await nextTick();
  assert.equal(f.v.includeFiscalTrace.value,false);
  assert.match(f.v.evidenceUrl.value,/companies\/2\//);
  assert.doesNotMatch(f.v.evidenceUrl.value,/include_fiscal_trace/);
 }finally{f.close();}
});

test('ECF requer situação, revisão e aba explícitas e descarta resultado no contexto antigo',async()=>{
 const f=await setup('accounting');try{
  f.v.selected.value='ecf';await nextTick();
  assert.equal(f.v.ecfStart.value,'2026-01-01');
  assert.equal(f.v.ecfQuery.value,'');
  f.v.ecfSituation.value='1';f.v.ecfRevision.value='ecf12-tables-2026-09-24';f.v.ecfSheet.value='L100B';
  assert.equal(f.v.ecfQuery.value,'');f.v.ecfEvent.value='2026-11-30';
  f.v.ecfCode.value='1';await nextTick();
  assert.match(f.v.ecfQuery.value,/event_date=2026-11-30&code=1$/);
  const task=f.v.reviewEcf(),old=f.pending.shift();
  f.state.period='2025-12';await nextTick();await nextTick();
  old.resolve({status:'reviewed_reference_rows',rows:[{code:'1'}]});await task;
  assert.equal(f.v.ecfResult.value,null);assert.equal(f.v.ecfRevision.value,'');assert.equal(f.v.ecfQuery.value,'');
  assert.equal(f.v.ecfStart.value,'2025-01-01');
 }finally{f.close();}
});
test('ECD conferência de abertura é opcional, somente exportação e reinicia ao trocar contexto',async()=>{
 const f=await setup('accounting');try{
  assert.doesNotMatch(f.v.evidenceUrl.value,/include_opening_trace/);
  f.v.includeOpeningTrace.value=true;
  assert.match(f.v.evidenceUrl.value,/&include_opening_trace=true$/);
  assert.equal(f.calls.filter(c=>c.options?.method==='POST').length,0);
  f.state.allowed=false; assert.equal(f.v.exportAllowed.value,false);
  f.state.allowed=true; f.state.companyId=2; await nextTick();
  assert.equal(f.v.includeOpeningTrace.value,false);
  assert.doesNotMatch(f.v.evidenceUrl.value,/include_opening_trace/);
 }finally{f.close();}
});
