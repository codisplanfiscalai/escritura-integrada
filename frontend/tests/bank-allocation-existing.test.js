import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {parse,compileScript} from '@vue/compiler-sfc';
import {createRenderer,reactive,nextTick} from 'vue';
const require=createRequire(import.meta.url),vueUrl=pathToFileURL(require.resolve('vue/dist/vue.runtime.esm-bundler.js')).href;
const formatUrl=new URL('../src/lib/format.js',import.meta.url).href,linkUrl=new URL('../src/lib/bank-link.js',import.meta.url).href;
test('rateio da baixa existente encaminha caixa e ID, jamais cria nova baixa',async()=>{
 const calls=[], state=reactive({companyId:1,period:'2026-11',module:'financial',contextBusy:false,allowed:true});
 const title={id:9,version:2,kind:'payable',cancelled:0,amount_cents:4000,allocations:[{settlement_id:7,amount_cents:1000}],
   settlements:[{id:7,amount_cents:1500,cash_cents:1600}]};
 const key='__bankAllocationFixture';
 globalThis[key]={state,scope:(p,id)=>'/companies/'+id+p,can:(r,a)=>a!=='read'||state.allowed,changed(){},notify(){},ask:async()=>true,
   api:async(p,o)=>{calls.push({p,o});return o?.method==='POST'?{}:[title];}};
 const mock='data:text/javascript;base64,'+Buffer.from(`export const {state,api,scope,changed,notify,ask,can}=globalThis.${key};`).toString('base64');
 const source=await readFile(new URL('../src/components/BankAllocation.vue',import.meta.url),'utf8');
 const code=compileScript(parse(source).descriptor,{id:key}).content.replace(/from ['"]vue['"]/g,`from '${vueUrl}'`)
  .replace(/from ['"]\.\.\/lib\/workspace['"]/g,`from '${mock}'`).replace(/from ['"]\.\.\/lib\/format['"]/g,`from '${formatUrl}'`)
  .replace(/from ['"]\.\.\/lib\/bank-link['"]/g,`from '${linkUrl}'`).replace(/import BaseModal from '[^']+';/,'const BaseModal={};');
 const component=(await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'))).default;
 let view;const original=component.setup;component.setup=(p,c)=>{view=original(p,c);return ()=>null;};
 const renderer=createRenderer({createComment:()=>({}),insert:()=>{},remove:()=>{},parentNode:()=>null,nextSibling:()=>null});
 const app=renderer.createApp(component,{bank:{id:11,amount_cents:-800,remaining_cents:800,suggested:{title_id:9,settlement_id:7,amount_cents:600}}});
 app.mount({});await nextTick();await nextTick();
 try{
  assert.equal(view.existing.value,true);assert.equal(view.invalid.value,false);assert.equal(view.rows.value[0].amount,'6,00');
  state.allowed=false;await view.save();assert.equal(calls.filter(x=>x.o?.method==='POST').length,0);
  state.allowed=true;view.rows.value[0].amount='6,01';assert.equal(view.invalid.value,true);await view.save();
  view.rows.value[0].amount='6,00';view.reason.value='Conferido';view.settle.value=true;await view.save();
  const sent=calls.filter(x=>x.o?.method==='POST');assert.equal(sent.length,1);
  assert.equal(sent[0].p,'/companies/1/banks/11/allocate');
  assert.equal(sent[0].o.body.settle,false);assert.deepEqual(sent[0].o.body.allocations,[{title_id:9,settlement_id:7,amount:'6.00',version:2}]);
 }finally{app.unmount();delete globalThis[key];}
});
