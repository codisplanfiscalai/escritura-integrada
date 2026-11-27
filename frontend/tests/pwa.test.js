import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const get = p => readFileSync(new URL('../' + p, import.meta.url));
const worker = get('public/sw.js').toString();
const origin = 'https://escriture.example';
function environment() {
  const handlers = Object.create(null), put = [], removed = [], requests = [];
  const online = new Response('online');
  const offline = new Response('<html>offline</html>', {headers:{'Content-Type':'text/html'}});
  let available = true, cached = null, claimed = false;
  const caches = {
    keys: async () => ['other-app-cache','escriture-public-offline-v1','escriture-public-offline-v2'],
    delete: async key => { removed.push(key); },
    open: async () => ({put:async (path,response) => { put.push(path); cached = response; },match:async () => cached}),
  };
  const self = {location:{origin},clients:{claim:async()=>{claimed=true;}},addEventListener:(name,fn)=>{handlers[name]=fn;}};
  runInNewContext(worker,{self,caches,URL,Response,fetch:async (input,options) => {
    requests.push([input,options]);
    if(input === '/offline.html') return offline;
    if(!available) throw Error('offline');
    return online;
  }});
  async function lifetime(name) { let promise;handlers[name]({waitUntil:p=>{promise=p;}});await promise; }
  function serve(path, mode='navigate', method='GET', host=origin) {
    let promise;handlers.fetch({request:{url:host+path,method,mode},respondWith:p=>{promise=p;}});
    return promise;
  }
  return {lifetime,serve,put,removed,requests,offline,online,disconnect:()=>{available=false;},wasClaimed:()=>claimed};
}
test('manifest links 192, 512 and maskable icon and installs only the app root',()=>{
  const manifest = JSON.parse(get('public/manifest.webmanifest'));
  assert.equal(manifest.name,'Escriture');
  assert.equal(manifest.start_url,'/');
  assert.equal(manifest.scope,'/');
  assert.equal(manifest.display,'standalone');
  for (const i of manifest.icons) {
    const file = get('public'+i.src), size = Number(i.sizes.split('x')[0]);
    assert.equal(file.readUInt32BE(16),size);
    assert.equal(file.readUInt32BE(20),size);
  }
  assert.ok(manifest.icons.some(i=>i.purpose==='maskable'));
  assert.match(get('index.html').toString(),/rel="manifest" href="\/manifest.webmanifest"/);
});
test('worker stores only offline page without cookies and cleans only its own old caches',async()=>{
  const e=environment();
  await e.lifetime('install');
  await e.lifetime('activate');
  assert.deepEqual(e.put,['/offline.html']);
  assert.deepEqual(e.removed,['escriture-public-offline-v1']);
  assert.equal(e.requests[0][1].credentials,'omit');
  assert.ok(e.wasClaimed());
});
test('navigation is network-first; login, API, filesystem, integrations and mutations are never intercepted',async()=>{
  const e=environment();
  await e.lifetime('install');
  assert.equal(await e.serve('/'),e.online);
  e.disconnect();
  assert.equal(await e.serve('/'),e.offline);
  for (const path of ['/api/session','/api/companies/1/documents','/integrations/v1/sync/files','/ferramentas/sqlite/','/assets/data.js','/baixar.zip']) {
    assert.equal(e.serve(path),undefined);
  }
  assert.equal(e.serve('/','cors','GET'),undefined);
  assert.equal(e.serve('/','navigate','POST'),undefined);
  assert.equal(e.serve('/','navigate','GET','https://outside.example'),undefined);
  assert.deepEqual(e.put,['/offline.html']);
});
