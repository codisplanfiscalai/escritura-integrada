/* Embedded UI. Host owns authenticated transport and context. No credentials here. */
(()=>{'use strict';
const names={scope:'Destino do pedido',target:'Empresa e competências da operação',company_name:'Nome da empresa',periods:'Competências',start:'Competência inicial',end:'Competência final',origin:'Origem',reference:'Referência',competence:'Competência do documento',eligible:'Aptos',pending:'Pendências',duplicates:'Duplicados',has_more:'Há mais itens',can_execute:'Há itens aptos para executar',date_confirmation:'Conferência das datas',note:'Observação',data:'Dados',person:'Pessoa',name:'Nome',birth_date:'Data de nascimento',source_attachment:'Documento de origem',attachment_id:'Anexo',selected:'Itens selecionados',items:'Itens',id:'Identificador',version:'Versão',changes:'Alterações',before:'Antes',after:'Depois',summary:'Prévia',context:'Contexto',company:'Empresa',school:'Escola',branch:'Estabelecimento',unit:'Unidade',period:'Período',environment:'Ambiente',module:'Módulo',portal:'Área',effects:'Efeitos',posting_date:'Data de escrituração',receipt_date:'Data de recebimento',posting_date_confirmed:'Conferi a competência de escrituração',cfop:'CFOP',document_overrides:'Revisão por documento',document_ids:'Documentos gravados',documents:'Documentos',documents_booked:'Documentos escriturados',documents_duplicate:'Documentos repetidos',documents_created:'Documentos criados',preview_hash:'Identificação da prévia',status:'Situação',previous_school:'Escola anterior',student_id:'Aluno',person_id:'Pessoa',record_id:'Registro',kind:'Tipo',model:'Modelo',all:'Todos',issue_date:'Emissão',number:'Número',total:'Total',partner_name:'Participante',native:'Resultado nativo',download:'Baixar',reason:'Motivo',limitations:'Limitações',requires_review:'Exige revisão',confidence:'Confiança da leitura',suggestions:'Campos sugeridos',field:'Campo',value:'Valor',evidence:'Origem',title:'Título',description:'Descrição',academic_year_id:'Ano letivo',unit_id:'Unidade',class_group_id:'Turma',capacity:'Vagas',starts_on:'Data inicial',ends_on:'Data final',phone:'Telefone',email:'E-mail',address:'Endereço',cpf:'CPF',cnpj:'CNPJ',mother_name:'Nome da mãe',father_name:'Nome do pai',nationality:'Nacionalidade',student_notes:'Observações do aluno',health_notes:'Observações de saúde',financial_effects:'Efeitos financeiros',external_effects:'Efeitos externos'};
const statuses={pending:'Aguardando aprovação',queued:'Na fila',executing:'Em execução',completed:'Concluída',blocked:'Bloqueada',uncertain:'Resultado inconclusivo',paused:'Pausada',revoked:'Aprovação revogada',cancelled:'Cancelada',attached:'Anexado',ready:'Disponível'};
function node(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=String(text);if(cls)n.className=cls;return n;}
function caption(key){return names[key]||String(key).replaceAll('_',' ');}
function button(text,run,primary=false){const b=node('button',text,primary?'primary':'');b.type='button';b.onclick=run;return b;}
function resolve(schema,root){if(schema?.$ref){const path=schema.$ref.replace(/^#\//,'').split('/');return path.reduce((v,k)=>v?.[k],root)||{};}if(schema?.anyOf)return resolve(schema.anyOf.find(s=>s.type!=='null')||{},root);return schema||{};}
function infer(value){if(Array.isArray(value))return{type:'array',items:infer(value[0]||'')};if(value&&typeof value==='object')return{type:'object',properties:Object.fromEntries(Object.entries(value).map(([k,v])=>[k,infer(v)]))};return{type:typeof value==='boolean'?'boolean':typeof value==='number'?'number':'string'};}
function formField(schema,value,key,required,root,depth=0){
 schema=resolve(schema,root);const type=Array.isArray(schema.type)?schema.type.find(t=>t!=='null'):schema.type;const box=node('div');
 if((type==='object'||schema.properties)&&depth<12){const group=node('fieldset');group.append(node('legend',caption(key)));const values=value&&typeof value==='object'?value:{};const definitions={...(schema.properties||{}),...Object.fromEntries(Object.keys(values).filter(k=>!(k in(schema.properties||{}))).map(k=>[k,infer(values[k])]))};const fields=[];const optional=node('details');optional.append(node('summary','Mais campos opcionais'));
 for(const [name,child]of Object.entries(definitions)){const needed=(schema.required||[]).includes(name);let enabled=needed||Object.hasOwn(values,name);const holder=node('div');let element;
 const activate=()=>{element=formField(child,values[name],name,needed,root,depth+1);holder.replaceChildren(element.node);};
 if(enabled)activate();else holder.append(button('Informar '+caption(name),()=>{enabled=true;activate();}));
 (enabled?group:optional).append(holder);fields.push({name,read:()=>enabled&&element?element.read():undefined});}
 if(optional.childElementCount>1)group.append(optional);box.append(group);return{node:box,read:()=>Object.fromEntries(fields.map(f=>[f.name,f.read()]).filter(([,v])=>v!==undefined))};}
 if(type==='array'&&depth<12){const group=node('fieldset');group.append(node('legend',caption(key)));const rows=[];const list=node('div');const add=v=>{const holder=node('div'),field=formField(schema.items||infer(v),v,String(rows.length+1),true,root,depth+1);const row={field,active:true};rows.push(row);holder.append(field.node,button('Remover da seleção',()=>{row.active=false;holder.remove();}));list.append(holder);};(Array.isArray(value)?value:[]).forEach(add);group.append(list,button('Adicionar item',()=>add(undefined)));box.append(group);return{node:box,read:()=>rows.filter(x=>x.active).map(x=>x.field.read())};}
 const label=node('label',caption(key));let input;
 if(schema.enum){input=node('select');for(const item of schema.enum){const opt=node('option',names[item]||item);opt.value=String(item);input.append(opt);}if(value!==undefined)input.value=String(value);}
 else{input=node('input');input.type=type==='boolean'?'checkbox':type==='number'||type==='integer'?'number':schema.format==='date'?'date':'text';if(input.type==='checkbox')input.checked=value===true;else input.value=value??schema.default??'';if(type==='integer')input.step='1';if(schema.minimum!==undefined)input.min=String(schema.minimum);if(schema.maximum!==undefined)input.max=String(schema.maximum);if(schema.maxLength)input.maxLength=schema.maxLength;}
 input.required=required&&input.type!=='checkbox';label.append(input);box.append(label);return{node:box,read:()=>input.type==='checkbox'?input.checked:type==='number'||type==='integer'?Number(input.value):input.value};
}
function tree(value,label,depth=0){const box=node('div');if(depth>10){box.textContent='Detalhamento disponível no módulo nativo.';return box;}if(value===null||value===undefined)return node('span','—');if(typeof value!=='object')return node('span',typeof value==='boolean'?(value?'Sim':'Não'):String(value));
 const entries=Array.isArray(value)?value.map((v,i)=>[String(i+1),v]):Object.entries(value);const details=node('details');details.open=depth<1;details.append(node('summary',caption(label||'Detalhes')+' · '+entries.length));const dl=node('dl');for(const[key,item]of entries.slice(0,300)){if(['binding','sealed','_private'].includes(key))continue;dl.append(node('dt',caption(key)));const dd=node('dd');dd.append(tree(item,key,depth+1));dl.append(dd);}if(entries.length>300)dl.append(node('p','Exibição parcial: consulte o resultado no módulo nativo.','argws-note'));details.append(dl);box.append(details);return box;}
function mount(element,options){
 let alive=true,busy=false,catalog=null,conversation=null,poll=null,lastRender='',lastAttempt=null;
 let recorder=null,stream=null,recordTimer=null,recorded=null,recordCancelled=false;
 const abort=new AbortController(),selection=new Map(),cards=new Map();
 const root=node('section',undefined,'argws-operator'+(options.docked?' argws-dock':''));
 root.setAttribute('aria-label','Conversa com o assistente');
 const header=node('header',undefined,'argws-chat-header'),identity=node('div');
 identity.append(node('strong','Assistente'),node('div',options.contextLabel||'Contexto ativo','argws-context'));
 const aiStatus=node('span','Conectando…','argws-provider');identity.append(aiStatus);header.append(node('span','✦','argws-avatar'),identity);
 const more=button('⋯',()=>{extra.hidden=!extra.hidden;if(!extra.hidden)loadExtras();});more.setAttribute('aria-label','Mais opções do assistente');more.title='Mais opções';header.append(more);
 if(options.close){const close=button('×',options.close);close.setAttribute('aria-label','Fechar assistente');close.title='Fechar (Esc)';header.append(close);}
 root.append(header);
 const error=node('p',undefined,'argws-error');error.hidden=true;error.setAttribute('role','alert');root.append(error);
 const timeline=node('div',undefined,'argws-messages');timeline.setAttribute('role','log');timeline.setAttribute('aria-label','Mensagens e resultados');timeline.setAttribute('aria-live','polite');root.append(timeline);
 const extra=node('section',undefined,'argws-extras');extra.hidden=true;
 const extraClose=button('Voltar à conversa',()=>{extra.hidden=true;message.focus();});extra.append(extraClose);
 const choices=node('select');choices.setAttribute('aria-label','Operação autorizada');choices.onchange=()=>choose(choices.value);extra.append(node('h3','Operações disponíveis'),choices);
 const editorBox=node('form',undefined,'argws-editor');editorBox.onsubmit=e=>e.preventDefault();extra.append(editorBox);
 const monitorPanel=node('div');extra.append(monitorPanel);
 if(options.onSettings)extra.append(button('Configurações de IA',options.onSettings));
 extra.append(button('Excluir conversa',()=>{if(window.confirm('Excluir a conversa, os anexos e as propostas privadas? Os registros oficiais serão preservados.'))run(async()=>{await request('/conversation/delete','POST',{id:conversation.id,revision:conversation.revision,confirmed:true});selection.clear();cards.clear();lastRender='';extra.hidden=true;await refresh();});}));root.append(extra);
 const composer=node('div',undefined,'argws-composer'),files=node('div',undefined,'argws-selected-files');composer.append(files);
 const voicePreview=node('div',undefined,'argws-voice-preview');voicePreview.hidden=true;composer.append(voicePreview);
 const message=node('textarea');message.rows=2;message.maxLength=8000;message.placeholder='Converse com o assistente…';message.setAttribute('aria-label','Mensagem para o assistente');composer.append(message);
 const tools=node('div',undefined,'argws-composer-tools'),file=node('input');file.type='file';file.multiple=true;file.hidden=true;file.accept='.xml,.zip,.pdf,.png,.jpg,.jpeg,.webp';file.setAttribute('aria-label','Anexos em lote');
 const plus=button('+',()=>file.click());plus.setAttribute('aria-label','Anexar arquivos');plus.title='Anexar arquivos';plus.classList.add('argws-plus');tools.append(plus,file);
 const mic=button('●',()=>record());mic.setAttribute('aria-label','Gravar mensagem de voz');mic.title='Gravar mensagem de voz';tools.append(mic);
 const progress=node('span','','argws-progress');progress.setAttribute('role','status');tools.append(progress);
 const send=button('Enviar',()=>sendMessage(),true);tools.append(send);composer.append(tools);
 const shareLabel=node('label',undefined,'argws-share'),share=node('input');share.type='checkbox';shareLabel.append(share,document.createTextNode('Permitir que a OpenAI leia os resultados e análises nesta conversa (revogável)'));shareLabel.hidden=true;composer.append(shareLabel);
 const notice=node('small','Mensagens vão à OpenAI. Originais dos anexos permanecem na aplicação.','argws-note');composer.append(notice);root.append(composer);element.replaceChildren(root);
 share.onchange=()=>{const enabled=share.checked;if(busy||!conversation){share.checked=!enabled;return;}run(async()=>{conversation=await request('/conversation/data-sharing','PUT',{id:conversation.id,revision:conversation.revision,enabled,confirmed:true});await refresh();},'Salvando preferência…');};
 message.onkeydown=event=>{if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();sendMessage();}};
 file.onchange=()=>{if(!file.files?.length)return;const values=[...file.files];file.value='';run(async()=>{const form=new FormData();values.forEach(value=>form.append('files',value));const result=await request('/attachments','POST',form);for(const item of result.items||result.attachments||[])selection.set(item.id,true);if(result.errors?.length)errorText(result.errors.map(e=>e.detail||e.name).join('\n'));await refresh();});};
 function errorText(text){if(!alive)return;error.hidden=!text;error.textContent=text;}
 async function request(path,method='GET',body){if(!alive)throw new DOMException('Contexto alterado','AbortError');const value=await options.request(path,{method,body,signal:abort.signal});if(!alive)throw new DOMException('Contexto alterado','AbortError');return value;}
 async function run(fn,label='Processando…'){
  if(busy||!alive)return;busy=true;errorText('');progress.textContent=label;send.disabled=plus.disabled=mic.disabled=true;message.readOnly=true;root.setAttribute('aria-busy','true');
  try{await fn();}catch(e){if(e.name!=='AbortError')errorText(e.message||'Não foi possível concluir o pedido.');}
  finally{busy=false;if(alive){progress.textContent='';send.disabled=plus.disabled=false;mic.disabled=!catalog?.ai?.voice_enabled;message.readOnly=false;root.removeAttribute('aria-busy');}}
 }
 function sendMessage(){
  if(!message.value.trim()||busy||recorder?.state==='recording')return;
  const data={text:message.value.trim(),attachments:[...selection].filter(([,v])=>v).map(([id])=>id),share_data:false};
  const serialized=JSON.stringify(data);if(lastAttempt?.payload!==serialized)lastAttempt={payload:serialized,key:crypto.randomUUID().replaceAll('-','')};
  run(async()=>{await request('/messages','POST',{...data,client_key:lastAttempt.key});message.value='';lastAttempt=null;await refresh(true);message.focus();},'O assistente está respondendo…');
 }
 function choose(id,value={},previous=null){
  const operation=catalog?.operations.find(op=>op.id===id);if(!operation)return;
  extra.hidden=false;choices.value=id;editorBox.replaceChildren(node('h3',operation.title));
  editorBox.append(node('p',operation.mode==='write'?'Confira os dados para preparar uma proposta. A gravação exige aprovação.':'Consulta aos dados autorizados da aplicação.','argws-note'));
  const editor=formField(operation.input_schema,value,'Dados',true,operation.input_schema);editorBox.append(editor.node);
  editorBox.append(button(operation.mode==='write'?'Preparar prévia':'Consultar / gerar',()=>run(async()=>{
   if(!editorBox.reportValidity())return;
   if(previous)await request('/operations/'+previous.id+'/control','POST',{revision:previous.revision,action:'revoke'});
   await request('/operations','POST',{operation:operation.id,arguments:editor.read(),client_key:crypto.randomUUID().replaceAll('-','')});extra.hidden=true;await refresh(true);
  }),true));
  if(operation.mode==='read'&&operation.id.endsWith('.list')){
   const minutes=node('input');minutes.type='number';minutes.min='1';minutes.max='10080';minutes.value='60';minutes.setAttribute('aria-label','Intervalo do acompanhamento em minutos');
   const label=node('label','Verificar pendências a cada (minutos)');label.append(minutes);editorBox.append(label,button('Ativar aviso privado',()=>run(async()=>{
    await request('/monitors','POST',{operation:operation.id,arguments:editor.read(),interval_seconds:Number(minutes.value)*60,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone||'America/Bahia',condition:{path:['items'],operator:'gt',value:0},title:operation.title});await loadExtras();
   })));
  }
 }
 function drawAnalysis(result){const card=node('div',undefined,'argws-card');card.append(node('strong','Análise dos anexos'),tree(result.items,'Resultado por arquivo'));for(const draft of result.drafts||[])card.append(button(draft.title,()=>choose(draft.operation,draft.arguments)));return card;}
 function drawOperation(row){
  if(cards.get(row.id)?.revision===row.revision)return cards.get(row.id).element;
  const card=node('article',undefined,'argws-card'+(row.status==='pending'?' argws-approval':''));card.dataset.operation=row.id;
  card.append(node('strong',row.title),node('span',statuses[row.status]||row.status,'argws-badge'));
  if(row.status==='pending'){
   card.append(node('p','Prévia '+row.revision+' · válida até '+new Date(row.expires_at*1000).toLocaleString('pt-BR'),'argws-note'),tree(row.preview.summary,'Conteúdo a aprovar'));
   const reason=node('input');reason.placeholder='Motivo da operação';reason.setAttribute('aria-label','Motivo da aprovação');reason.maxLength=1000;
   const check=node('input');check.type='checkbox';const label=node('label',undefined,'argws-check');label.append(check,document.createTextNode('Conferi o destino, os itens, os valores e os efeitos desta versão.'));
   if(row.preview.summary.can_execute===false){card.append(node('p','Nenhum item apto. Revise as pendências antes de preparar outra proposta.','argws-note'),button('Ajustar proposta',()=>choose(row.operation,row.arguments,row)));}else card.append(reason,label,button('Aprovar e executar',()=>run(async()=>{if(!check.checked||reason.value.trim().length<3)throw Error('Confira a proposta e informe o motivo da operação.');await request('/operations/'+row.id+'/approve','POST',{revision:row.revision,preview_hash:row.preview_hash,confirmed:true,reason:reason.value});await refresh();}),true),button('Ajustar proposta',()=>choose(row.operation,row.arguments,row)));
  }
  if(row.error)card.append(node('p',row.error.detail,'argws-error'));
  if(row.result){card.append(tree(row.result,'Resultado da aplicação'));const outputs=row.result.periods||[{result:row.result}];for(const output of outputs){const value=output.result;if(value?.download&&options.download)card.append(button('Baixar documento gerado'+(output.period?' · '+output.period:''),()=>run(()=>options.download(value.download,value.artifact?.name||'documento.pdf'))));}}
  const actions=row.status==='pending'?['revoke']:row.status==='queued'?['pause','cancel','revoke']:row.status==='paused'?['resume','cancel']:['uncertain','blocked'].includes(row.status)?['recover']:[];
  for(const action of actions)card.append(button({revoke:'Revogar',pause:'Pausar',cancel:'Cancelar',resume:'Retomar',recover:'Verificar resultado nativo'}[action],()=>run(async()=>{await request('/operations/'+row.id+'/control','POST',{revision:row.revision,action});await refresh();})));
  cards.set(row.id,{revision:row.revision,element:card});return card;
 }
 async function refresh(scroll=false){
  const data=await request('/conversation');conversation=data.conversation;share.checked=data.data_sharing_active===true;
  const stamp=JSON.stringify([data.messages.map(m=>[m.id,m.revision]),data.operations.map(o=>[o.id,o.revision]),data.notifications.map(n=>[n.id,n.revision])]);
  if(stamp!==lastRender){
   const nearBottom=timeline.scrollHeight-timeline.scrollTop-timeline.clientHeight<90;lastRender=stamp;timeline.replaceChildren();
   if(!data.messages.length){const welcome=node('div',undefined,'argws-welcome');welcome.append(node('span','✦','argws-welcome-avatar'),node('h2','Como posso ajudar?'),node('p','Converse, anexe documentos ou peça ajuda com o trabalho neste contexto.'));if(!catalog?.ai?.configured)welcome.append(node('p','A conversa com IA ficará disponível quando a OpenAI for configurada.','argws-note'));timeline.append(welcome);}
   const rendered=new Set();for(const item of [...data.messages].reverse()){
    const bubble=node('article',undefined,'argws-message '+item.role);bubble.append(node('small',item.role==='user'?'Você':'Assistente'),node('div',item.text));
    if(item.sources?.length){const source=node('details',undefined,'argws-sources');source.append(node('summary','Fontes consultadas'));for(const s of item.sources)source.append(node('p',s.title+' · '+s.path+' · '+s.version));bubble.append(source);}
    for(const issue of item.tool_errors||[])bubble.append(node('p',issue.detail,'argws-error'));
    timeline.append(bubble);for(const analysis of item.analyses||[])timeline.append(drawAnalysis(analysis));
    for(const id of item.operations||[]){const row=data.operations.find(o=>o.id===id);if(row){timeline.append(drawOperation(row));rendered.add(id);}}
   }
   for(const row of [...data.operations].reverse())if(!rendered.has(row.id))timeline.append(drawOperation(row));
   for(const note of data.notifications||[])if(note.status==='open'){const card=node('aside',undefined,'argws-card');card.append(node('strong',note.title),node('p',note.recommendation));timeline.append(card);}
   if(scroll||nearBottom)timeline.scrollTop=timeline.scrollHeight;
  }
  files.replaceChildren();for(const attachment of data.attachments){if(!selection.has(attachment.id))selection.set(attachment.id,false);const chip=node('label',undefined,'argws-file-chip'),check=node('input');check.type='checkbox';check.checked=selection.get(attachment.id);check.onchange=()=>selection.set(attachment.id,check.checked);chip.append(check,node('span',attachment.name+' · '+Math.ceil(attachment.size/1024)+' KB'));files.append(chip);}
  if(data.attachments.length)files.append(button('Analisar seleção',()=>run(async()=>{const ids=[...selection].filter(([,v])=>v).map(([id])=>id);if(!ids.length)throw Error('Selecione os anexos que deseja analisar.');const result=await request('/attachments/analyze','POST',{ids});timeline.append(drawAnalysis(result));timeline.scrollTop=timeline.scrollHeight;})));
 }
 async function loadExtras(){
  try{const data=await request('/monitors');monitorPanel.replaceChildren(node('h3','Acompanhamentos privados'));if(!data.items.length)monitorPanel.append(node('p','Nenhum acompanhamento ativo.','argws-note'));
   for(const item of data.items){const card=node('div',undefined,'argws-card');card.append(node('strong',item.title),node('p',(statuses[item.status]||item.status)+' · '+item.timezone),node('p','Última: '+(item.last_check?new Date(item.last_check*1000).toLocaleString('pt-BR'):'Aguardando')+' · Próxima: '+new Date(item.next_check*1000).toLocaleString('pt-BR'),'argws-note'));if(item.last_error)card.append(node('p',item.last_error.detail,'argws-error'));if(item.status!=='closed')for(const action of [item.status==='active'?'pause':'resume',item.muted?'unmute':'mute','close'])card.append(button({pause:'Pausar',resume:'Retomar',mute:'Silenciar',unmute:'Reativar avisos',close:'Encerrar'}[action],()=>run(async()=>{await request('/monitors/'+item.id+'/control','POST',{revision:item.revision,action});await loadExtras();})));monitorPanel.append(card);}
  }catch(e){if(alive&&e.name!=='AbortError')errorText(e.message);}
 }
 function stopRecording(cancel=false){recordCancelled=cancel;clearTimeout(recordTimer);if(recorder?.state==='recording')recorder.stop();stream?.getTracks().forEach(t=>t.stop());stream=null;mic.textContent='●';mic.setAttribute('aria-label','Gravar mensagem de voz');progress.textContent='';}
 async function record(){
  if(recorder?.state==='recording'){stopRecording();return;}
  if(busy||!catalog?.ai?.voice_enabled)return;
  if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){errorText('Este navegador não oferece gravação de áudio. Você pode digitar a mensagem.');return;}
  try{
   const acquired=await navigator.mediaDevices.getUserMedia({audio:true});if(!alive){acquired.getTracks().forEach(t=>t.stop());return;}stream=acquired;
   const type=['audio/webm;codecs=opus','audio/mp4','audio/ogg;codecs=opus'].find(t=>MediaRecorder.isTypeSupported(t));if(!type)throw Error('Formato de gravação não suportado neste navegador.');
   const chunks=[];let total=0;recordCancelled=false;recorded=null;voicePreview.hidden=true;recorder=new MediaRecorder(stream,{mimeType:type});
   recorder.ondataavailable=e=>{if(e.data.size){total+=e.data.size;if(total>8000000){stopRecording(true);errorText('A gravação ultrapassou 8 MB. Grave uma mensagem menor.');}else chunks.push(e.data);}};
   recorder.onstop=()=>{if(!alive||recordCancelled)return;recorded=new Blob(chunks,{type});voicePreview.replaceChildren(node('p','Gravação pronta. Envie à OpenAI para transcrever e revise o texto antes de enviar.'));voicePreview.append(button('Transcrever com OpenAI',()=>run(async()=>{const form=new FormData();form.append('file',recorded,'gravacao');form.append('confirmed','true');const result=await request('/transcriptions','POST',form);message.value=(message.value?message.value+'\n':'')+result.text;recorded=null;voicePreview.hidden=true;message.focus();},'Transcrevendo…')),button('Descartar gravação',()=>{recorded=null;voicePreview.hidden=true;}));voicePreview.hidden=false;};
   recorder.start(1000);mic.textContent='■';mic.setAttribute('aria-label','Parar gravação');progress.textContent='Gravando · até 2 minutos';recordTimer=setTimeout(()=>stopRecording(),120000);
  }catch(e){stopRecording(true);errorText(e.name==='NotAllowedError'?'Permita o microfone para gravar uma mensagem.':e.message);}
 }
 function key(event){if(event.key==='Escape'&&options.close){event.preventDefault();options.close();}}
 document.addEventListener('keydown',key);
 run(async()=>{
  catalog=await request('/catalog');const ai=catalog.ai||{};aiStatus.textContent=ai.enabled&&ai.configured?'OpenAI · '+ai.model:'IA não configurada';mic.disabled=!ai.voice_enabled;mic.title=ai.voice_enabled?'Gravar mensagem de voz':'Ative a transcrição nas configurações de IA';shareLabel.hidden=!ai.allow_data;
  if(ai.error)errorText(ai.error);choices.replaceChildren(node('option','Escolher uma operação'));choices.firstChild.value='';for(const operation of catalog.operations){const option=node('option',operation.title);option.value=operation.id;choices.append(option);}
  await refresh();message.focus();poll=setInterval(()=>{if(!busy&&!root.querySelector('.argws-approval input:focus'))refresh().catch(e=>{if(alive&&e.name!=='AbortError')errorText(e.message);});},5000);
 },'Abrindo conversa…');
 return{destroy(){alive=false;abort.abort();clearInterval(poll);stopRecording(true);recorded=null;document.removeEventListener('keydown',key);element.replaceChildren();}};
}
window.ARGWSOperator={version:'0.5.0',mount};
})();
