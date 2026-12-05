/* Shared provider-neutral parameters. The host enforces native administrator access. */
(()=>{'use strict';
function mount(element,options){
 let alive=true,state=null,models=[],catalogLoaded=false,loading=false,saving=false,sequence=0;
 const abort=new AbortController();
 const el=(tag,text)=>{const e=document.createElement(tag);if(text)e.textContent=text;return e;};
 const form=el('form');form.className='argws-settings';
 form.append(el('h2','Parâmetros do agente'),el('p','Selecione o modelo que o agente usará nas conversas.'));
 const error=el('p');error.setAttribute('role','status');form.append(error);
 const fields={},selections={model:'',transcription_model:''};
 for(const[name,title,type]of [['enabled','Ativar conversa com IA','checkbox'],['api_key','Chave da API','password'],['remove_key','Remover a chave cadastrada','checkbox'],['model','Modelo do agente','select'],['transcription_model','Modelo de transcrição','select'],['max_output_tokens','Limite de tokens por resposta','number'],['allow_data','Permitir que o usuário autorize o envio de resultados e análises por conversa, com revogação','checkbox'],['voice_enabled','Habilitar gravação e transcrição de voz','checkbox']]){
  const label=el('label'),input=el(type==='select'?'select':'input');if(type!=='select')input.type=type;input.name=name;input.autocomplete=name==='api_key'?'new-password':'off';input.setAttribute('aria-label',title);
  if(type==='checkbox'){label.className='argws-check';label.append(input,document.createTextNode(title));}else label.append(document.createTextNode(title),input);
  fields[name]=input;form.append(label);
  if(type==='select')input.onchange=()=>{selections[name]=input.value;};
 }
 fields.max_output_tokens.min='512';fields.max_output_tokens.max='16384';fields.api_key.maxLength=512;
 const catalogBox=el('div');catalogBox.className='argws-model-catalog';
 const searchLabel=el('label','Buscar modelo'),search=el('input');search.type='search';search.setAttribute('aria-label','Buscar modelo');search.placeholder='Filtrar a lista pelo nome';searchLabel.append(search);
 const refresh=el('button','Atualizar lista de modelos');refresh.type='button';refresh.onclick=()=>loadModels();
 const catalogNote=el('p');catalogNote.className='argws-note';catalogNote.setAttribute('role','status');catalogBox.append(searchLabel,refresh,catalogNote);fields.model.parentElement.before(catalogBox);
 search.oninput=()=>renderModels();
 const compatibility=el('p','A lista reúne os modelos disponíveis para esta chave. Para o agente, escolha um modelo de conversa com suporte a ferramentas. Para voz, escolha um modelo de transcrição.');compatibility.className='argws-note';fields.transcription_model.parentElement.after(compatibility);
 const note=el('p','As mensagens são processadas pelo serviço de IA configurado. Originais de anexos não são enviados. Resultados e análises só são compartilhados com autorização por conversa, que pode ser revogada. Revise a transcrição antes de enviar. A cobrança segue a conta da API configurada.');note.className='argws-note';form.append(note);
 const save=el('button','Salvar configurações');save.type='submit';save.className='primary';form.append(save);
 const reset=el('button','Descartar edição');reset.type='button';reset.dataset.action='reset';reset.onclick=()=>{++sequence;loading=false;models=[];catalogLoaded=false;fill();if(state?.has_key)void loadModels();};form.append(reset);element.replaceChildren(form);
 function controls(){save.disabled=!state||loading||saving;reset.disabled=!state||saving;refresh.disabled=!state||loading||saving||fields.remove_key.checked||!(state.has_key||fields.api_key.value.trim());search.disabled=loading||saving;for(const input of Object.values(fields))input.disabled=!state||saving;for(const name of Object.keys(selections))fields[name].disabled=!state||loading||saving;}
 function renderModels(){
  const query=search.value.trim().toLocaleLowerCase('pt-BR'),shown=models.filter(item=>item.id.toLocaleLowerCase('pt-BR').includes(query));
  for(const name of Object.keys(selections)){
   const input=fields[name],selected=selections[name];input.replaceChildren();const placeholder=el('option',loading?'Carregando modelos…':'Selecione um modelo');placeholder.value='';input.append(placeholder);
   if(selected&&!shown.some(item=>item.id===selected)){
    const found=models.some(item=>item.id===selected);const saved=el('option',selected+(catalogLoaded&&!found?' · não retornado na consulta':''));saved.value=selected;input.append(saved);
   }
   for(const item of shown){const option=el('option',item.id);option.value=item.id;input.append(option);}input.value=selected;
  }
 }
 function fill(){if(!state)return;for(const[name,input]of Object.entries(fields)){if(name in selections){selections[name]=state[name]||'';continue;}if(input.type==='checkbox')input.checked=state[name]===true;else input.value=name==='api_key'?'':state[name]??'';}search.value='';fields.api_key.placeholder=state.has_key?'Chave cadastrada · deixe vazio para manter':'Informe a chave da API';renderModels();controls();}
 async function request(method,body){const r=await options.request({method,body,signal:abort.signal});if(!alive)throw new DOMException('Tela fechada','AbortError');return r;}
 async function loadModels(){
  if(!state||loading||saving)return;if(typeof options.models!=='function'){catalogNote.textContent='Atualize a aplicação para consultar os modelos disponíveis.';return;}
  const token=++sequence;loading=true;catalogNote.textContent='Consultando os modelos disponíveis…';controls();renderModels();
  try{const result=await options.models({method:'POST',body:{revision:state.revision,api_key:fields.api_key.value.trim()},signal:abort.signal});if(!alive||token!==sequence)return;
   if(!Array.isArray(result.items)||result.items.some(item=>!item||typeof item.id!=='string')||result.revision!==state.revision)throw Error('A lista de modelos não pôde ser validada. Atualize os parâmetros.');
   models=result.items;catalogLoaded=true;catalogNote.textContent=models.length?models.length+' modelos disponíveis. A seleção só é aplicada ao salvar.':'Nenhum modelo foi retornado para esta chave.';
  }catch(ex){if(alive&&token===sequence&&ex.name!=='AbortError')catalogNote.textContent=ex.message;}
  finally{if(alive&&token===sequence){loading=false;renderModels();controls();}}
 }
 function credentialChanged(){++sequence;loading=false;models=[];catalogLoaded=false;catalogNote.textContent='Atualize a lista para consultar os modelos desta chave.';renderModels();controls();}
 fields.api_key.oninput=credentialChanged;fields.remove_key.onchange=credentialChanged;
 form.onsubmit=async e=>{
  e.preventDefault();if(!state||save.disabled)return;saving=true;controls();error.textContent='';
  const data={revision:state.revision};for(const[name,input]of Object.entries(fields))data[name]=name in selections?selections[name]:input.type==='checkbox'?input.checked:input.type==='number'?Number(input.value):input.value.trim();
  try{state=await request('PUT',data);fill();error.textContent='Configuração salva. O agente usará o modelo selecionado.';}catch(ex){if(alive&&ex.name!=='AbortError')error.textContent=ex.message;}finally{if(alive){saving=false;controls();}}
 };
 controls();request('GET').then(r=>{state=r;fill();if(state.has_key)void loadModels();else catalogNote.textContent='Informe a chave da API e atualize a lista para selecionar o modelo.';}).catch(e=>{if(alive&&e.name!=='AbortError')error.textContent=e.message;});
 return{destroy(){alive=false;++sequence;abort.abort();fields.api_key.value='';element.replaceChildren();}};
}
window.ARGWSSettings={version:'0.7.0',mount};
})();
