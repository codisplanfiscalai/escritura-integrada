import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {parse,compileScript} from '@vue/compiler-sfc';
import {createRenderer,reactive,nextTick} from 'vue';
const require=createRequire(import.meta.url),vueUrl=pathToFileURL(require.resolve('vue/dist/vue.runtime.esm-bundler.js')).href;
let counter=0;
async function setup(env='beta-producao'){
 const calls=[],pending=[],state=reactive({companyId:1,session:{user:{id:7}}});
 const key='__inboxTest'+(++counter);
 globalThis[key]={state,api:(path,opts)=>{calls.push({path,opts});return new Promise(resolve=>pending.push(resolve));},scope:p=>'/companies/'+state.companyId+p,can:()=>true,navigate:()=>{}};
 const mock='data:text/javascript;base64,'+Buffer.from('export const {state,api,scope,can,navigate}=globalThis.'+key).toString('base64');
 const source=await readFile(new URL('../src/components/IntegrationInbox.vue',import.meta.url),'utf8');
 const code=compileScript(parse(source).descriptor,{id:key}).content.replace(/from ['"]vue['"]/g,`from '${vueUrl}'`).replace(/from ['"]\.\.\/lib\/workspace['"]/g,`from '${mock}'`).replace(/import Icon from '[^']+';/,'const Icon={};').replace(/import \{dateTime\} from '[^']+';/,'const dateTime=x=>x;');
 const component=(await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'))).default;
 let view;const original=component.setup;component.setup=(p,c)=>{view=original(p,c);return ()=>null;};
 const renderer=createRenderer({createComment:()=>({}),insert:()=>{},remove:()=>{},parentNode:()=>null,nextSibling:()=>null});
 const app=renderer.createApp(component,{env,period:'2026-11'});app.mount({});
 pending.shift()([]);await nextTick();await nextTick();
 return {calls,pending,state,get v(){return view;},close(){app.unmount();delete globalThis[key];}};
}
test('fila documental independe de BETA/PILOTO e descarta respostas antigas',async()=>{
 const f=await setup('piloto-producao-restrita');
 try{
  assert.match(f.calls[0].path,/env=piloto-producao-restrita/);
  const old=f.v.refresh(),oldResolve=f.pending.shift();
  f.v.queueMode.value='documental';f.v.changeQueue();
  assert.match(f.calls.at(-1).path,/env=documental/);
  f.pending.shift()([{protocol:'novo',env:'documental'}]);await nextTick();await nextTick();
  oldResolve([{protocol:'antigo',env:'piloto-producao-restrita'}]);await old;
  assert.equal(f.v.batches.value[0].protocol,'novo');
  assert.equal(f.v.selected.value.length,0);
  assert.equal(f.v.detail.value,null);
 }finally{f.close();}
});
test('produção documental pode preparar na competência, piloto e arquivo pendente não',async()=>{
 const f=await setup('piloto-producao-restrita');
 try{
  const file={preparation_allowed:true,competence:'2026-11',document_environment:'beta-producao'};
  assert.equal(f.v.canPrepare(file),false);
  f.v.queueMode.value='documental';
  assert.equal(f.v.canPrepare(file),true);
  assert.equal(f.v.canPrepare({...file,preparation_allowed:false,document_environment:'piloto-producao-restrita'}),false);
  assert.equal(f.v.canPrepare({...file,competence:'2026-10'}),false);
  assert.equal(f.v.canPrepare({...file,automatic_posting:{status:'booked'}}),false);
  assert.equal(f.v.canPrepare({...file,document_environment:null}),true);
 }finally{f.close();}
});
