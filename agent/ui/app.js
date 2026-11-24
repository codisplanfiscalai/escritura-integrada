const invoke=window.__TAURI__.core.invoke;
const el=id=>document.getElementById(id);
async function refresh(first=false){
 try{
  const s=await invoke('status');
  if(first && s.config){
   for(const k of ['url','company','est','env'])el(k).value=s.config[k];
   el('dirs').value=s.config.dirs.join('\n');
  }
  el('health').textContent=s.error||'';
  const rows=s.files.map(f=>{
   const tr=document.createElement('tr');tr.insertCell().textContent=f.name;
   tr.insertCell().textContent=f.receipt?new Date(f.delivered*1000).toLocaleString('pt-BR')+' · '+f.receipt:f.error||'Aguardando envio';
   return tr;
  });
  el('files').replaceChildren(...rows);
 }catch(e){el('message').textContent=String(e)}
}
el('choose').onclick=async()=>{const p=await invoke('folder');if(p)el('dirs').value=[...new Set([...el('dirs').value.split('\n').filter(Boolean),p])].join('\n')};
el('settings').onsubmit=async event=>{
 event.preventDefault();const config={company:Number(el('company').value),dirs:el('dirs').value.split('\n').filter(Boolean)};
 for(const k of ['url','est','env','token'])config[k]=el(k).value.trim();
 try{await invoke('configure',{config});el('message').textContent='Pareamento confirmado.';el('token').value='';await refresh()}catch(e){el('message').textContent=String(e)}
};
refresh(true);setInterval(()=>refresh(),5000);

el('update').onclick=async()=>{try{el('message').textContent=await invoke('install_update')}catch(e){el('message').textContent=String(e)}};

el('enroll').onclick = async () => {
 const fingerprint = el('fingerprint').value.trim();
 if (!/^[0-9a-f]{64}$/i.test(fingerprint)) {
  el('message').textContent = 'Informe os 64 caracteres da impressão digital do distribuidor.';
  return;
 }
 try { el('message').textContent = await invoke('enroll_update_key', {fingerprint}); }
 catch (error) { el('message').textContent = String(error); }
};
