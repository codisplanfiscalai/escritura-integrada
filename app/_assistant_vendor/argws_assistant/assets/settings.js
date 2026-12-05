/* Same configuration UI in every host; transport must enforce native admin ACL. */
(()=>{'use strict';
function mount(element,options){
 let alive=true,state=null;const abort=new AbortController();
 const el=(tag,text)=>{const e=document.createElement(tag);if(text)e.textContent=text;return e;};
 const form=el('form');form.className='argws-settings';form.append(el('h2','Assistente · OpenAI'),el('p','Configure o modelo e a chave da API usados nesta instalação. Salvar não faz uma chamada paga.'));
 const error=el('p');error.setAttribute('role','status');form.append(error);
 const fields={};
 for(const[name,title,type]of [['enabled','Ativar conversa com a OpenAI','checkbox'],['model','Modelo GPT (identificador da API)','text'],['api_key','Chave da API OpenAI','password'],['remove_key','Remover a chave cadastrada','checkbox'],['max_output_tokens','Limite de tokens por resposta','number'],['allow_data','Permitir que o usuário autorize o envio de resultados e análises por conversa, com revogação','checkbox'],['voice_enabled','Habilitar gravação e transcrição de voz com a OpenAI','checkbox'],['transcription_model','Modelo de transcrição','text']]){
  const label=el('label'),input=el('input');input.type=type;input.name=name;input.autocomplete=name==='api_key'?'new-password':'off';input.setAttribute('aria-label',title);if(type==='checkbox'){label.className='argws-check';label.append(input,document.createTextNode(title));}else label.append(document.createTextNode(title),input);fields[name]=input;form.append(label);
 }
 fields.max_output_tokens.min='512';fields.max_output_tokens.max='16384';fields.api_key.maxLength=512;fields.model.maxLength=120;fields.transcription_model.maxLength=120;
 const note=el('p','As mensagens são enviadas à OpenAI. Originais de anexos não são enviados. Resultados e análises só são compartilhados com autorização do usuário por conversa, com revogação. Transcrições precisam ser revisadas antes de enviar. A cobrança segue a conta da API configurada.');note.className='argws-note';form.append(note);
 const save=el('button','Salvar configurações');save.type='submit';save.className='primary';form.append(save);const reset=el('button','Descartar edição');reset.type='button';reset.onclick=()=>fill();form.append(reset);element.replaceChildren(form);
 function fill(){if(!state)return;for(const[name,input]of Object.entries(fields)){if(input.type==='checkbox')input.checked=state[name]===true;else input.value=name==='api_key'?'':state[name]??'';}fields.api_key.placeholder=state.has_key?'Chave cadastrada · deixe vazio para manter':'Informe a chave da API';}
 async function request(method,body){const r=await options.request({method,body,signal:abort.signal});if(!alive)throw new DOMException('Tela fechada','AbortError');return r;}
 form.onsubmit=async e=>{e.preventDefault();if(!state||save.disabled)return;save.disabled=true;error.textContent='';const data={revision:state.revision,provider:'openai'};for(const[name,input]of Object.entries(fields))data[name]=input.type==='checkbox'?input.checked:input.type==='number'?Number(input.value):input.value.trim();try{state=await request('PUT',data);fill();error.textContent='Configuração salva. Nenhuma chamada à OpenAI foi realizada.';}catch(ex){if(alive&&ex.name!=='AbortError')error.textContent=ex.message;}finally{if(alive)save.disabled=false;}};
 save.disabled=true;request('GET').then(r=>{state=r;fill();save.disabled=false;}).catch(e=>{if(alive&&e.name!=='AbortError')error.textContent=e.message;});
 return{destroy(){alive=false;abort.abort();fields.api_key.value='';element.replaceChildren();}};
}
window.ARGWSSettings={version:'0.6.1',mount};
})();
