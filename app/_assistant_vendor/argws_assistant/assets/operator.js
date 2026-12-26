/* Embedded UI. Host owns authenticated transport and context. No credentials here. */
(()=>{'use strict';
const names={scope:'Destino do pedido',target:'Empresa e competências da operação',company_name:'Nome da empresa',year:'Exercício',tax_id:'CNPJ',trade_name:'Nome fantasia',regime:'Regime tributário',monthly_summary:'Resumo por competência',sources_count:'Arquivos encontrados',eligible_documents:'Documentos aptos',pending_documents:'Documentos pendentes',duplicate_documents:'Documentos duplicados',periods:'Competências',start:'Competência inicial',end:'Competência final',origin:'Origem',reference:'Referência',competence:'Competência do documento',eligible:'Aptos',pending:'Pendências',duplicates:'Duplicados',has_more:'Há mais itens',can_execute:'Há itens aptos para executar',date_confirmation:'Conferência das datas',note:'Observação',data:'Dados',person:'Pessoa',name:'Nome',birth_date:'Data de nascimento',source_attachment:'Documento de origem',attachment_id:'Anexo',selected:'Itens selecionados',items:'Itens',id:'Identificador',version:'Versão',changes:'Alterações',before:'Antes',after:'Depois',summary:'Prévia',context:'Contexto',company:'Empresa',school:'Escola',branch:'Estabelecimento',unit:'Unidade',period:'Período',environment:'Ambiente',module:'Módulo',portal:'Área',effects:'Efeitos',posting_date:'Data de escrituração',receipt_date:'Data de recebimento',posting_date_confirmed:'Conferi a competência de escrituração',cfop:'CFOP',document_overrides:'Revisão por documento',document_ids:'Documentos gravados',documents:'Documentos',documents_booked:'Documentos escriturados',documents_duplicate:'Documentos repetidos',documents_created:'Documentos criados',preview_hash:'Identificação da prévia',status:'Situação',previous_school:'Escola anterior',student_id:'Aluno',person_id:'Pessoa',record_id:'Registro',kind:'Tipo',model:'Modelo',all:'Todos',issue_date:'Emissão',number:'Número',total:'Total',partner_name:'Participante',native:'Resultado nativo',download:'Baixar',reason:'Motivo',limitations:'Limitações',requires_review:'Exige revisão',confidence:'Confiança da leitura',suggestions:'Campos sugeridos',field:'Campo',value:'Valor',evidence:'Origem',title:'Título',description:'Descrição',academic_year_id:'Ano letivo',unit_id:'Unidade',class_group_id:'Turma',capacity:'Vagas',starts_on:'Data inicial',ends_on:'Data final',phone:'Telefone',email:'E-mail',address:'Endereço',cpf:'CPF',cnpj:'CNPJ',mother_name:'Nome da mãe',father_name:'Nome do pai',nationality:'Nacionalidade',student_notes:'Observações do aluno',health_notes:'Observações de saúde',financial_effects:'Efeitos financeiros',external_effects:'Efeitos externos'};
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
// Results remain local. This is presentation, never a source of authorization or links.
Object.assign(names,{row_count:'Registros no documento',count:'Quantidade',totals:'Totais',scope_note:'Abrangência',native_report:'Dados do relatório',result:'Resultado',results:'Resultados',rows:'Registros',records:'Registros',amount:'Valor',amount_cents:'Valor',balance:'Saldo',paid:'Pago',due:'A pagar',due_on:'Vencimento',due_date:'Vencimento',student_name:'Aluno',class_name:'Turma',unit_name:'Unidade',school_name:'Instituição',academic_year:'Ano letivo',class_group:'Turma',enrollment_number:'Matrícula',enrollments:'Matrículas',active:'Ativos',draft:'Rascunhos',suspended:'Suspensos',documents_pending:'Documentos pendentes',students_pending:'Alunos com pendências',scanned_students:'Alunos consultados',message:'Resultado',detail:'Detalhes',warnings:'Atenção',errors:'Pendências',page:'Página',page_size:'Registros por página',quantity:'Quantidade',code:'Código',currency:'Moeda',subtotal:'Subtotal',discount:'Desconto',tax:'Tributo',tax_total:'Total de tributos',total_amount:'Valor total',gross_total:'Valor bruto',net_total:'Valor líquido',icms_base:'Base do ICMS',icms_value:'ICMS',ipi_value:'IPI',service_total:'Total de serviços',direction:'Movimento',access_key:'Chave do documento',issuer_name:'Emitente',recipient_name:'Destinatário',series:'Série',document_number:'Número do documento',document_type:'Documento',imported:'Importados',booked:'Escriturados',skipped:'Ignorados',failed:'Falhas',created:'Criados',updated:'Atualizados',deleted:'Excluídos',truncated:'Exibição parcial'});
const values={...statuses,'fiscal-entries':'Livro de entradas','fiscal-outputs':'Livro de saídas',active:'Ativo',draft:'Rascunho',suspended:'Suspenso',booked:'Escriturado',paid:'Pago',open:'Em aberto',approved:'Aprovado',rejected:'Recusado',failed:'Falhou',inbound:'Entrada',outbound:'Saída'};
const hiddenResultKeys=new Set(['binding','sealed','_private','artifact','artifacts','download','download_url','sha256','hash','preview_hash','request_hash','fingerprint','revision','version','created_at','updated_at','conversation','operation','execution_id','client_key','native','native_result','executed','arguments','page_size']);
function resultEntries(value){return Object.entries(value).filter(([key,v])=>!hiddenResultKeys.has(key)&&!key.startsWith('_')&&v!==null&&v!==undefined&&v!==''&&!(key==='model'&&typeof v==='string')&&!(key==='id'||key.endsWith('_id'))&&!(typeof v==='string'&&/^(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{64})$/i.test(v)));}
function humanValue(value,key=''){
 if(value===null||value===undefined||value==='')return '—';if(typeof value==='boolean')return value?'Sim':'Não';
 if(typeof value==='number')return key.endsWith('_cents')?new Intl.NumberFormat('pt-BR',{style:'currency',currency:'BRL'}).format(value/100):new Intl.NumberFormat('pt-BR',{maximumFractionDigits:6}).format(value);
 if(typeof value==='string'){if(/^\d{4}-\d{2}-\d{2}$/.test(value))return value.split('-').reverse().join('/');if(/^\d{4}-\d{2}$/.test(value))return value.slice(5)+'/'+value.slice(0,4);return values[value]||value;}
 return '';
}
function dataTable(rows,keys,label,depth){
 const wrap=node('div',undefined,'argws-table-wrap');wrap.tabIndex=0;wrap.setAttribute('role','region');wrap.setAttribute('aria-label',label||'Resultados');
 const table=node('table',undefined,'argws-table'),head=node('thead'),line=node('tr'),body=node('tbody');for(const key of keys)line.append(node('th',caption(key)));head.append(line);table.append(head,body);wrap.append(table);
 let shown=0;const more=button('Mostrar mais registros',()=>append());more.dataset.allowBusy='1';
 function append(){const next=Math.min(shown+20,rows.length);for(const row of rows.slice(shown,next)){const tr=node('tr');for(const key of keys){const td=node('td');td.append(dataView(row[key],key,depth+1));tr.append(td);}body.append(tr);}shown=next;more.textContent=`Mostrar mais registros (${shown} de ${rows.length})`;more.hidden=shown>=rows.length;}
 append();wrap.append(more);return wrap;
}
function dataView(value,label='',depth=0){
 if(value===null||typeof value!=='object')return node('span',humanValue(value,label));
 const out=node('div',undefined,'argws-result');if(depth>10)return node('p','Detalhamento disponível no módulo da aplicação.','argws-note');
 if(Array.isArray(value)){
  if(!value.length)return node('p','Nenhum registro encontrado para os critérios informados.','argws-note');
  if(value.every(v=>v&&typeof v==='object'&&!Array.isArray(v))){const keys=[...new Set(value.flatMap(v=>resultEntries(v).map(([k])=>k)))];if(keys.length)return dataTable(value,keys,label?caption(label):'Resultados',depth);}
  const list=node('ul');for(const item of value.slice(0,300)){const li=node('li');li.append(dataView(item,'',depth+1));list.append(li);}out.append(list);if(value.length>300)out.append(node('p',`Exibindo 300 de ${value.length} itens. Refine a consulta para ver os demais.`,'argws-note'));return out;
 }
 const entries=resultEntries(value),facts=node('dl',undefined,'argws-facts');
 for(const[key,item]of entries){if(typeof item==='object')continue;if(['message','detail','note','scope_note','limitations'].includes(key)){out.append(node('p',String(item),key==='limitations'?'argws-note':''));continue;}if(key==='has_more'||key==='truncated'){if(item)out.append(node('p','Há mais registros. Peça a próxima página ou refine os critérios.','argws-note'));continue;}const group=node('div');group.append(node('dt',caption(key)),node('dd',humanValue(item,key)));facts.append(group);}
 if(facts.childElementCount)out.prepend(facts);
 for(const[key,item]of entries){if(typeof item!=='object')continue;const section=node('section');section.append(node('h4',caption(key)),dataView(item,key,depth+1));out.append(section);}
 return out;
}
function richText(text){
 const raw=String(text||'').trim(),candidate=raw.replace(/^```(?:json)?\s*\n?/i,'').replace(/\n?```$/,'');
 if(/^[{[]/.test(candidate)){try{const value=JSON.parse(candidate);if(value&&typeof value==='object'){const message=['answer','message','text','content'].map(k=>value[k]).find(v=>typeof v==='string');if(message)return richText(message);return dataView(value);}}catch{}}
 const out=node('div',undefined,'argws-prose');let list=null,code=null;
 function inline(parent,value){for(const part of String(value).split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/g)){if(part.startsWith('**')&&part.endsWith('**'))parent.append(node('strong',part.slice(2,-2)));else if(part.startsWith('`')&&part.endsWith('`'))parent.append(node('code',part.slice(1,-1)));else parent.append(document.createTextNode(part));}}
 const lines=String(text||'').split('\n'),cells=line=>line.trim().replace(/^\|/,'').replace(/\|$/,'').split('|').map(v=>v.trim());
 for(let i=0;i<lines.length;i++){const line=lines[i];
  if(!code && /^\s*```(?:json)?\s*$/i.test(line)){
   const end=lines.findIndex((v,j)=>j>i&&v.trim()==='```');
   if(end>i){const block=lines.slice(i+1,end).join('\n');try{const parsed=JSON.parse(block);if(parsed&&typeof parsed==='object'){out.append(richText(block));i=end;list=null;continue;}}catch{}}
  }
  if(line.trim().startsWith('```')){if(code)code=null;else{const pre=node('pre');code=node('code');pre.append(code);out.append(pre);}list=null;continue;}
  if(code){code.append(document.createTextNode(line+'\n'));continue;}
  if(line.includes('|')&&i+1<lines.length&&cells(lines[i+1]).every(cell=>/^:?-{3,}:?$/.test(cell))){const headers=cells(line),wrap=node('div',undefined,'argws-table-wrap'),table=node('table',undefined,'argws-table'),head=node('tr');wrap.tabIndex=0;for(const h of headers){const th=node('th');inline(th,h);head.append(th);}const thead=node('thead');thead.append(head);table.append(thead);const body=node('tbody');i+=2;for(;i<lines.length&&lines[i].includes('|');i++){const tr=node('tr');for(const c of cells(lines[i])){const td=node('td');inline(td,c);tr.append(td);}body.append(tr);}i--;table.append(body);wrap.append(table);out.append(wrap);list=null;continue;}
  const item=line.match(/^\s*([-*]|\d+\.)\s+(.+)$/);if(item){const tag=/\d/.test(item[1])?'OL':'UL';if(!list||list.tagName!==tag){list=node(tag.toLowerCase());out.append(list);}const li=node('li');inline(li,item[2]);list.append(li);continue;}
  list=null;if(!line.trim())continue;const heading=line.match(/^#{1,4}\s+(.+)$/);const p=node(heading?'h3':'p');inline(p,heading?heading[1]:line);out.append(p);
 }
 return out;
}
function microphone(){
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('width','18');svg.setAttribute('height','18');svg.setAttribute('aria-hidden','true');svg.style.verticalAlign='middle';
 const path=document.createElementNS(svg.namespaceURI,'path');path.setAttribute('d','M12 15a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v7a3 3 0 0 0 3 3Zm-7-4v1a7 7 0 0 0 14 0v-1M12 19v3M8 22h8');path.setAttribute('fill','none');path.setAttribute('stroke','currentColor');path.setAttribute('stroke-width','1.5');path.setAttribute('stroke-linecap','round');svg.append(path);return svg;
}
function floating(root,header){
 let key='',moving=null,frame=null,full=false,restore=null;
 const move=button('⠿',()=>{});move.className='argws-move';move.setAttribute('aria-label','Mover conversa');move.title='Arraste a conversa · Alt + setas';header.prepend(move);
 const expand=button('⛶',()=>{if(full){full=false;root.classList.remove('argws-expanded');place(restore);}else{restore=rect();full=true;root.classList.add('argws-expanded');root.style.left=root.style.top='8px';root.style.right=root.style.bottom='auto';root.style.width=(innerWidth-16)+'px';root.style.height=(innerHeight-16)+'px';}expand.setAttribute('aria-label',full?'Restaurar tamanho da conversa':'Expandir conversa');});expand.setAttribute('aria-label','Expandir conversa');expand.title='Expandir / restaurar';header.insertBefore(expand,header.querySelector('[aria-label="Fechar assistente"]'));
 const resize=button('◢',()=>{});resize.className='argws-resize';resize.setAttribute('aria-label','Redimensionar conversa');resize.title='Arraste para redimensionar · Alt + setas';root.append(resize);
 function rect(){const r=root.getBoundingClientRect();return{x:r.x,y:r.y,w:r.width,h:r.height};}
 function place(r){if(!r)return;const w=Math.min(Math.max(320,r.w),innerWidth-16),h=Math.min(Math.max(280,r.h),innerHeight-16);root.style.width=w+'px';root.style.height=h+'px';root.style.left=Math.max(8,Math.min(r.x,innerWidth-w-8))+'px';root.style.top=Math.max(8,Math.min(r.y,innerHeight-h-8))+'px';root.style.right=root.style.bottom='auto';}
 function save(){if(!key||full)return;try{localStorage.setItem(key,JSON.stringify(rect()));}catch{}}
 function down(event,mode){if(full||event.button!==0)return;if(mode==='move'&&event.target.closest('button,input,a')!==move&&event.target.closest('button,input,a'))return;event.preventDefault();moving={id:event.pointerId,x:event.clientX,y:event.clientY,r:rect(),mode};header.setPointerCapture?.(event.pointerId);root.classList.add('argws-dragging');}
 function drag(event){if(!moving||moving.id!==event.pointerId)return;const dx=event.clientX-moving.x,dy=event.clientY-moving.y;const r=moving.mode==='resize'?{...moving.r,w:moving.r.w+dx,h:moving.r.h+dy}:{...moving.r,x:moving.r.x+dx,y:moving.r.y+dy};cancelAnimationFrame(frame);frame=requestAnimationFrame(()=>place(r));}
 function up(event){if(!moving||moving.id!==event.pointerId)return;cancelAnimationFrame(frame);const dx=event.clientX-moving.x,dy=event.clientY-moving.y;place(moving.mode==='resize'?{...moving.r,w:moving.r.w+dx,h:moving.r.h+dy}:{...moving.r,x:moving.r.x+dx,y:moving.r.y+dy});moving=null;root.classList.remove('argws-dragging');save();}
 function keys(event,mode){if(!event.altKey||!event.key.startsWith('Arrow'))return;event.preventDefault();const r=rect(),x=event.key==='ArrowLeft'?-20:event.key==='ArrowRight'?20:0,y=event.key==='ArrowUp'?-20:event.key==='ArrowDown'?20:0;place(mode==='move'?{...r,x:r.x+x,y:r.y+y}:{...r,w:r.w+x,h:r.h+y});save();}
 function viewport(){if(full){root.style.width=(innerWidth-16)+'px';root.style.height=(innerHeight-16)+'px';}else if(innerWidth<=600){for(const p of ['left','top','right','bottom','width','height'])root.style[p]='';}else place(rect());}
 header.onpointerdown=e=>down(e,'move');resize.onpointerdown=e=>{e.stopPropagation();down(e,'resize');};move.onkeydown=e=>keys(e,'move');resize.onkeydown=e=>keys(e,'resize');window.addEventListener('pointermove',drag);window.addEventListener('pointerup',up);window.addEventListener('pointercancel',up);window.addEventListener('resize',viewport);
 return{identify(owner){key='argws-chat-window:'+owner;try{const r=JSON.parse(localStorage.getItem(key));if(innerWidth>600&&r&&['x','y','w','h'].every(k=>Number.isFinite(r[k])))place(r);}catch{}},destroy(){cancelAnimationFrame(frame);window.removeEventListener('pointermove',drag);window.removeEventListener('pointerup',up);window.removeEventListener('pointercancel',up);window.removeEventListener('resize',viewport);}};
}
function mount(element,options){
 let alive=true,busy=false,catalog=null,conversation=null,poll=null,lastRender='',lastAttempt=null,activeTurn=null,watching=false,refreshing=null,refreshAgain=false,scrollNext=false;
 let recorder=null,stream=null,recordTimer=null,recorded=null,voiceState='idle',voiceEpoch=0,voiceStarted=0,voiceDuration='00:00',transcriptionStarted=0,voiceRequest=null,transferState=null;
 const pendingMessages=new Map(),receivedFiles=new Map();
 const abort=new AbortController(),selection=new Map(),cards=new Map();
 const root=node('section',undefined,'argws-operator'+(options.docked?' argws-dock':''));
 root.setAttribute('aria-label','Conversa com o assistente');
 const header=node('header',undefined,'argws-chat-header'),identity=node('div');
 identity.append(node('strong','Assistente'),node('div',options.contextLabel||'Contexto ativo','argws-context'));
 header.title=options.contextLabel||'Contexto ativo';
 const aiStatus=node('span','Conectando…','argws-provider');identity.append(aiStatus);header.append(node('span','✦','argws-avatar'),identity);
 const more=button('⋯',()=>{extra.hidden=!extra.hidden;if(!extra.hidden)loadExtras();});more.setAttribute('aria-label','Mais opções do assistente');more.title='Mais opções';header.append(more);
 if(options.close){const close=button('×',options.close);close.setAttribute('aria-label','Fechar assistente');close.title='Fechar (Esc)';header.append(close);}
 root.append(header);
 const error=node('p',undefined,'argws-error');error.hidden=true;error.setAttribute('role','alert');root.append(error);
 const timeline=node('div',undefined,'argws-messages');timeline.setAttribute('role','log');timeline.setAttribute('aria-label','Mensagens e resultados');timeline.setAttribute('aria-live','polite');root.append(timeline);
 const live=node('article',undefined,'argws-live argws-message assistant');live.hidden=true;const liveLabel=node('small','Assistente'),liveText=node('div'),activity=node('div',undefined,'argws-activity');activity.setAttribute('role','status');const liveClock=node('small',undefined,'argws-response-time');live.append(liveLabel,liveText,activity,liveClock);
 const jump=button('↓ Novas mensagens',()=>{timeline.scrollTop=timeline.scrollHeight;jump.hidden=true;});jump.className='argws-jump';jump.hidden=true;root.append(jump);
 const extra=node('section',undefined,'argws-extras');extra.hidden=true;
 const extraClose=button('Voltar à conversa',()=>{extra.hidden=true;message.focus();});extra.append(extraClose);
 const choices=node('select');choices.setAttribute('aria-label','Operação autorizada');choices.onchange=()=>choose(choices.value);extra.append(node('h3','Operações disponíveis'),choices);
 const editorBox=node('form',undefined,'argws-editor');editorBox.onsubmit=e=>e.preventDefault();extra.append(editorBox);
 const monitorPanel=node('div');extra.append(monitorPanel);
 extra.append(button('Excluir conversa',()=>{if(window.confirm('Excluir a conversa, os anexos e as propostas privadas? Os registros oficiais serão preservados.'))run(async()=>{await request('/conversation/delete','POST',{id:conversation.id,revision:conversation.revision,confirmed:true});selection.clear();cards.clear();pendingMessages.clear();receivedFiles.clear();transferState=null;transferPanel.hidden=true;lastRender='';extra.hidden=true;await refresh();});}));root.append(extra);
 const composer=node('div',undefined,'argws-composer'),files=node('div',undefined,'argws-selected-files');composer.append(files);
 const transferPanel=node('div',undefined,'argws-transfer');transferPanel.hidden=true;composer.append(transferPanel);
 const voicePreview=node('div',undefined,'argws-voice-preview');voicePreview.hidden=true;composer.append(voicePreview);
 const message=node('textarea');message.rows=2;message.maxLength=8000;message.placeholder='Converse com o assistente…';message.setAttribute('aria-label','Mensagem para o assistente');composer.append(message);
 const tools=node('div',undefined,'argws-composer-tools'),file=node('input');file.type='file';file.multiple=true;file.hidden=true;file.accept='.xml,.zip,.pdf,.png,.jpg,.jpeg,.webp';file.setAttribute('aria-label','Anexos em lote');
 const plus=button('+',()=>file.click());plus.setAttribute('aria-label','Anexar arquivos');plus.title='Anexar arquivos';plus.classList.add('argws-plus');tools.append(plus,file);
 const mic=button('',()=>record());mic.append(microphone());mic.setAttribute('aria-label','Gravar mensagem de voz');mic.title='Gravar mensagem de voz';tools.append(mic);
 const progress=node('span','','argws-progress');progress.setAttribute('role','status');tools.append(progress);
 const stop=button('■',()=>{if(activeTurn)run(async()=>{activeTurn=await request('/turns/'+activeTurn.id+'/cancel','POST',{});drawLive();await refresh();},'Interrompendo…');});stop.setAttribute('aria-label','Interromper resposta');stop.title='Interromper a resposta e novos passos';stop.hidden=true;
 const send=button('Enviar ↑',()=>sendMessage(),true);send.setAttribute('aria-label','Enviar');tools.append(stop,send);composer.append(tools);
 const shareLabel=node('label',undefined,'argws-share'),share=node('input');share.type='checkbox';shareLabel.append(share,document.createTextNode('Permitir que o agente use os resultados e análises nesta conversa (revogável)'));shareLabel.hidden=true;composer.append(shareLabel);
 const notice=node('small','Enter envia · Shift + Enter quebra a linha','argws-note argws-compose-hint');composer.append(notice);root.append(composer);element.replaceChildren(root);
 const windowControl=options.docked?floating(root,header):null;
 share.onchange=()=>{const enabled=share.checked;if(busy||!conversation){share.checked=!enabled;return;}run(async()=>{conversation=await request('/conversation/data-sharing','PUT',{id:conversation.id,revision:conversation.revision,enabled,confirmed:true});await refresh();},'Salvando preferência…');};
 message.onkeydown=event=>{if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();sendMessage();}};
 file.onchange=()=>{
  if(!file.files?.length||busy)return;const values=[...file.files];file.value='';
  transferState={started:Date.now(),loaded:0,total:null,label:'Enviando arquivos',names:values.map(value=>value.name)};drawTransfer();
  run(async()=>{
   try{const form=new FormData();values.forEach(value=>form.append('files',value));const result=await request('/attachments','POST',form,{onUploadProgress:updateTransfer});
    const accepted=result.items||result.attachments||[];for(const item of accepted){selection.set(item.id,true);receivedFiles.set(item.id,item);}
    transferState.label=accepted.length+' arquivo(s) anexado(s)';transferState.finished=Date.now();drawTransfer();drawFiles([]);
    if(result.errors?.length)errorText(result.errors.map(e=>e.detail||e.name).join('\n'));await refresh();
   }catch(e){transferState.label='Envio não confirmado. Confira os anexos antes de tentar novamente.';transferState.finished=Date.now();drawTransfer();throw e;}
  },'Enviando arquivos…');
 };
 function updateTransfer(value){if(!alive||!transferState||transferState.finished)return;transferState.loaded=value.loaded;transferState.total=value.total;if(value.total&&value.loaded>=value.total)transferState.label='Envio concluído · validando arquivos';drawTransfer();}
 function elapsed(start,end=Date.now()){const seconds=Math.max(0,Math.floor((end-start)/1000));return Math.floor(seconds/60).toString().padStart(2,'0')+':'+(seconds%60).toString().padStart(2,'0');}
 function drawTransfer(){
  if(!transferState)return;transferPanel.hidden=false;const t=transferState;transferPanel.replaceChildren(node('small',t.names.join(' · ')),node('div',t.label+' · '+elapsed(t.started,t.finished)));
  if(!t.finished){const bar=node('progress');bar.max=100;bar.setAttribute('aria-label','Progresso do envio de arquivos');if(t.total){bar.value=Math.min(100,t.loaded/t.total*100);transferPanel.append(node('small',Math.round(bar.value)+'% · '+Math.ceil(t.loaded/1024)+' / '+Math.ceil(t.total/1024)+' KB'));}transferPanel.append(bar);}
 }
 function drawFiles(attachments){
  for(const item of attachments)receivedFiles.delete(item.id);
  const items=[...attachments,...receivedFiles.values()];files.replaceChildren();
  for(const attachment of items){if(!selection.has(attachment.id))selection.set(attachment.id,false);const chip=node('label',undefined,'argws-file-chip'),check=node('input');check.type='checkbox';check.checked=selection.get(attachment.id);check.onchange=()=>selection.set(attachment.id,check.checked);chip.append(check,node('span',attachment.name+' · '+Math.ceil(attachment.size/1024)+' KB'));files.append(chip);}
  if(items.length)files.append(button('Analisar seleção',()=>run(async()=>{const ids=[...selection].filter(([,v])=>v).map(([id])=>id);if(!ids.length)throw Error('Selecione os anexos que deseja analisar.');const result=await request('/attachments/analyze','POST',{ids});timeline.append(drawAnalysis(result));timeline.scrollTop=timeline.scrollHeight;})));
  syncComposer();
 }

 function errorText(text){if(!alive)return;error.hidden=!text;error.textContent=text;}
 async function request(path,method='GET',body,extra={}){if(!alive)throw new DOMException('Contexto alterado','AbortError');const signal=extra.signal?AbortSignal.any([abort.signal,extra.signal]):abort.signal;const value=await options.request(path,{...extra,method,body,signal,cache:'no-store'});if(!alive)throw new DOMException('Contexto alterado','AbortError');return value;}
 function syncComposer(){
  // Native action controls created by a refresh must reflect the current request.
  // Otherwise a visible analysis/approval button can silently ignore its click.
  for(const area of [timeline,files,extra,voicePreview])for(const control of area.querySelectorAll('button:not([data-allow-busy])')){
   if(busy&&!control.disabled){control.disabled=true;control.dataset.argwsBusy='1';}
   else if(!busy&&control.dataset.argwsBusy){control.disabled=false;delete control.dataset.argwsBusy;}
  }
  const ongoing=activeTurn&&['queued','running'].includes(activeTurn.status),recording=['requesting','recording','stopping'].includes(voiceState);send.disabled=busy||!catalog||ongoing||recording;plus.disabled=busy||recording;mic.disabled=busy||!catalog?.ai?.voice_enabled||['requesting','stopping'].includes(voiceState);stop.hidden=!ongoing;share.disabled=busy||recording;}
 async function run(fn,label='Processando…'){
  if(busy||!alive)return;busy=true;errorText('');progress.textContent=label;syncComposer();root.setAttribute('aria-busy','true');
  try{await fn();}catch(e){if(e.name!=='AbortError')errorText(e.message||'Não foi possível concluir o pedido.');}
  finally{busy=false;if(alive){progress.textContent='';syncComposer();root.removeAttribute('aria-busy');}}
 }
 function drawPending(){
  if(!alive)return;
  for(const pending of pendingMessages.values()){
   pending.state.textContent=({sending:'Enviando',sent:'Enviada · aguardando resposta',failed:'Envio não confirmado · confira a conexão'}[pending.status])+' · '+elapsed(pending.started,pending.finished);
   if(!pending.element.isConnected)timeline.append(pending.element);
  }
 }
 function sendMessage(){
  if(!message.value.trim()||busy||activeTurn&&['queued','running'].includes(activeTurn.status)||['requesting','recording','stopping'].includes(voiceState))return;
  const data={text:message.value.trim(),attachments:[...selection].filter(([,v])=>v).map(([id])=>id),share_data:false};
  const serialized=JSON.stringify(data);if(lastAttempt?.payload!==serialized)lastAttempt={payload:serialized,key:crypto.randomUUID().replaceAll('-','')};
  const key=lastAttempt.key;message.value='';if(voiceState==='ready'){voiceState='idle';voicePreview.hidden=true;}
  let pending=pendingMessages.get(key);if(!pending){const bubble=node('article',undefined,'argws-message user argws-pending'),state=node('small');bubble.dataset.clientKey=key;bubble.append(node('small','Você'),node('div',data.text),state);pending={element:bubble,state,started:Date.now(),status:'sending'};pendingMessages.set(key,pending);}else{pending.status='sending';pending.finished=null;}
  timeline.querySelector('.argws-welcome')?.remove();drawPending();timeline.scrollTop=timeline.scrollHeight;
  run(async()=>{let accepted=false;try{
   if(catalog?.chat?.mode==='durable'){activeTurn=await request('/turns','POST',{...data,client_key:key});drawLive();void watchTurn();}else await request('/messages','POST',{...data,client_key:key});
   accepted=true;pending.status='sent';pending.finished=Date.now();drawPending();lastAttempt=null;await refresh(true);
  }catch(e){if(accepted){errorText('Mensagem enviada. Reconectando a atualização da conversa…');return;}pending.status='failed';pending.finished=Date.now();drawPending();if(!message.value)message.value=data.text;await refresh().catch(()=>{});throw e;}},'Enviando mensagem…');
 }
 function drawLive(){
  const near=timeline.scrollHeight-timeline.scrollTop-timeline.clientHeight<100,ongoing=activeTurn&&['queued','running'].includes(activeTurn.status);live.hidden=!ongoing;syncComposer();
  if(ongoing){const partial=activeTurn.partial_text||'';const structured=/^\s*(?:[\[{]|```(?:json)?\s*$)/m.test(partial)||partial.includes('```json');liveLabel.textContent=activeTurn.partial_text?'Assistente · respondendo':'Assistente';liveText.replaceChildren(richText(structured?'':partial));activity.textContent=(activeTurn.label||(activeTurn.status==='queued'?'Pedido recebido. Preparando resposta…':'Preparando resposta…'));timeline.querySelector('.argws-welcome')?.remove();timeline.append(live);if(near)timeline.scrollTop=timeline.scrollHeight;else jump.hidden=false;}
 }
 async function watchTurn(){
  if(watching||!activeTurn||!['queued','running'].includes(activeTurn.status)||!alive)return;watching=true;const id=activeTurn.id;
  try{while(alive&&activeTurn?.id===id&&['queued','running'].includes(activeTurn.status)){
   const previous=activeTurn.operations?.join('|'),revision=activeTurn.revision;const latest=await request('/turns/'+id+'?after='+revision+'&wait=15');if(latest&&activeTurn?.id===id&&latest.revision>=activeTurn.revision)activeTurn=latest;if(error.textContent==='Não foi possível atualizar a resposta. Reconectando o acompanhamento…')errorText('');drawLive();
   if(previous!==activeTurn.operations?.join('|'))void refresh().catch(()=>{});if(activeTurn?.revision===revision)await new Promise(resolve=>setTimeout(resolve,250));
  }if(alive){if(activeTurn?.error)errorText(activeTurn.error.detail);await refresh();}}
  catch(e){if(alive&&e.name!=='AbortError'){errorText('Não foi possível atualizar a resposta. Reconectando o acompanhamento…');}}
  finally{watching=false;if(alive)syncComposer();}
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
 function drawAnalysis(result){const card=node('div',undefined,'argws-card');card.append(node('strong','Análise dos anexos'),dataView(result.items,'Resultado por arquivo'));for(const draft of result.drafts||[])card.append(button(draft.title,()=>choose(draft.operation,draft.arguments)));return card;}
 function drawDownloads(card,result){
  const seen=new Set();
  function walk(value,depth=0){if(!value||typeof value!=='object'||depth>12)return;
   const artifact=value.artifact,path=value.download;
   if(artifact&&typeof path==='string'&&path.startsWith('/')&&!path.startsWith('//')&&!seen.has(path)){
    seen.add(path);const name=artifact.name||'Documento',file=node('section',undefined,'argws-document');
    file.append(node('strong',artifact.title||name));const size=Number(artifact.size);file.append(node('small',[String(artifact.kind||'Arquivo').toUpperCase(),Number.isFinite(size)?new Intl.NumberFormat('pt-BR',{maximumFractionDigits:1}).format(size/1024)+' KB':'',artifact.status==='ready'?'Pronto para baixar':'Arquivo indisponível'].filter(Boolean).join(' · ')));
    if(options.download&&artifact.status==='ready'){
     const status=node('span',undefined,'argws-note');status.setAttribute('role','status');
     const download=button('Baixar '+name,async()=>{if(!alive||download.disabled)return;download.disabled=true;download.textContent='Baixando…';status.textContent='Preparando download';try{await options.download(path,name);if(alive)status.textContent='Download iniciado';}catch(e){if(alive&&e.name!=='AbortError')status.textContent=e.message||'Não foi possível baixar. Tente novamente.';}finally{if(alive){download.disabled=false;download.textContent='Baixar '+name;}}},true);download.dataset.allowBusy='1';file.append(download,status);
    }else file.append(node('p','O arquivo ainda não está disponível para download.','argws-note'));
    card.append(file);
   }
   for(const[key,item]of Object.entries(value))if(!['artifact','binding','sealed','_private'].includes(key))walk(item,depth+1);
  }
  walk(result);
 }
 function drawOperation(row){
  if(cards.get(row.id)?.revision===row.revision)return cards.get(row.id).element;
  const card=node('article',undefined,'argws-card'+(row.status==='pending'?' argws-approval':''));card.dataset.operation=row.id;
  card.append(node('strong',row.result?.artifact?.title||row.title),node('span',statuses[row.status]||row.status,'argws-badge'));
  if(row.status==='pending'){
   card.append(node('p','Prévia '+row.revision+' · válida até '+new Date(row.expires_at*1000).toLocaleString('pt-BR'),'argws-note'),dataView(row.preview.summary,'Conteúdo a aprovar'));
   const details=node('details');details.append(node('summary','Conferir todos os campos da proposta'),tree(row.preview.summary,'Conteúdo a aprovar'));card.append(details);
   const reason=node('input');reason.placeholder='Motivo da operação';reason.setAttribute('aria-label','Motivo da aprovação');reason.maxLength=1000;
   const check=node('input');check.type='checkbox';const label=node('label',undefined,'argws-check');label.append(check,document.createTextNode('Conferi o destino, os itens, os valores e os efeitos desta versão.'));
   if(row.preview.summary.can_execute===false){card.append(node('p','Nenhum item apto. Revise as pendências antes de preparar outra proposta.','argws-note'),button('Ajustar proposta',()=>choose(row.operation,row.arguments,row)));}else card.append(reason,label,button('Aprovar e executar',()=>run(async()=>{if(!check.checked||reason.value.trim().length<3)throw Error('Confira a proposta e informe o motivo da operação.');await request('/operations/'+row.id+'/approve','POST',{revision:row.revision,preview_hash:row.preview_hash,confirmed:true,reason:reason.value});await refresh();}),true),button('Ajustar proposta',()=>choose(row.operation,row.arguments,row)));
  }
  if(row.error)card.append(node('p',row.error.detail,'argws-error'));
  if(row.result){
   drawDownloads(card,row.result);card.append(dataView(row.result));
   const action=row.status==='completed'&&options.resultAction?.(row.operation,row.result);
   if(action)card.append(button(action.label,()=>run(action.run),true));
  }
  const actions=row.status==='pending'?['revoke']:row.status==='queued'?['pause','cancel','revoke']:row.status==='paused'?['resume','cancel']:['uncertain','blocked'].includes(row.status)?['recover']:[];
  for(const action of actions)card.append(button({revoke:'Revogar',pause:'Pausar',cancel:'Cancelar',resume:'Retomar',recover:'Verificar resultado nativo'}[action],()=>run(async()=>{await request('/operations/'+row.id+'/control','POST',{revision:row.revision,action});await refresh();})));
  cards.set(row.id,{revision:row.revision,element:card});return card;
 }
 async function refresh(scroll=false){
  scrollNext=scrollNext||scroll;if(refreshing){refreshAgain=true;return refreshing;}
  refreshing=(async()=>{do{refreshAgain=false;const scroll=scrollNext;scrollNext=false;await loadConversation(scroll);}while(alive&&refreshAgain);})();
  try{return await refreshing;}finally{refreshing=null;}
 }
 async function loadConversation(scroll=false){
  const data=await request('/conversation');conversation=data.conversation;share.checked=data.data_sharing_active===true;
  if(data.ai)updateAI(data.ai);
  for(const item of data.messages){if(item.client_key&&pendingMessages.has(item.client_key)){pendingMessages.get(item.client_key).element.remove();pendingMessages.delete(item.client_key);}}
  if(data.turns){const current=data.turns.find(t=>t.id===activeTurn?.id),pending=data.turns.find(t=>['queued','running'].includes(t.status));if(current&&current.revision>=(activeTurn?.revision||0))activeTurn=current;else if(!activeTurn||!['queued','running'].includes(activeTurn.status))activeTurn=pending||null;}
  const stamp=JSON.stringify([data.messages.map(m=>[m.id,m.revision]),data.operations.map(o=>[o.id,o.revision]),data.notifications.map(n=>[n.id,n.revision])]);
  if(stamp!==lastRender){
   const nearBottom=timeline.scrollHeight-timeline.scrollTop-timeline.clientHeight<90;lastRender=stamp;timeline.replaceChildren();
   if(!data.messages.length&&!pendingMessages.size){const welcome=node('div',undefined,'argws-welcome');welcome.append(node('span','✦','argws-welcome-avatar'),node('h2','Como posso ajudar?'),node('p','Converse, anexe documentos ou peça ajuda com o trabalho neste contexto.'));if(!catalog?.ai?.configured)welcome.append(node('p',catalog?.ai?.error?'O serviço do assistente precisa de atenção da administração.':'Peça ao administrador para configurar o assistente em Sistema.','argws-note'));timeline.append(welcome);}
   const rendered=new Set();for(const item of [...data.messages].reverse()){
    const bubble=node('article',undefined,'argws-message '+item.role);bubble.append(node('small',item.role==='user'?'Você · enviada':'Assistente'),item.role==='assistant'?richText(item.text):node('div',item.text));

    for(const issue of item.tool_errors||[])bubble.append(node('p',issue.detail,'argws-error'));
    timeline.append(bubble);for(const analysis of item.analyses||[])timeline.append(drawAnalysis(analysis));
    for(const id of item.operations||[]){const row=data.operations.find(o=>o.id===id);if(row){timeline.append(drawOperation(row));rendered.add(id);}}
   }
   for(const row of [...data.operations].reverse())if(!rendered.has(row.id))timeline.append(drawOperation(row));
   for(const note of data.notifications||[])if(note.status==='open'){const card=node('aside',undefined,'argws-card');card.append(node('strong',note.title),node('p',note.recommendation));timeline.append(card);}
   if(scroll||nearBottom)timeline.scrollTop=timeline.scrollHeight;
  }
  drawFiles(data.attachments);drawPending();
  drawLive();if(activeTurn&&['queued','running'].includes(activeTurn.status))void watchTurn();
 }
 async function loadExtras(){
  try{const data=await request('/monitors');monitorPanel.replaceChildren(node('h3','Acompanhamentos privados'));if(!data.items.length)monitorPanel.append(node('p','Nenhum acompanhamento ativo.','argws-note'));
   for(const item of data.items){const card=node('div',undefined,'argws-card');card.append(node('strong',item.title),node('p',(statuses[item.status]||item.status)+' · '+item.timezone),node('p','Última: '+(item.last_check?new Date(item.last_check*1000).toLocaleString('pt-BR'):'Aguardando')+' · Próxima: '+new Date(item.next_check*1000).toLocaleString('pt-BR'),'argws-note'));if(item.last_error)card.append(node('p',item.last_error.detail,'argws-error'));if(item.status!=='closed')for(const action of [item.status==='active'?'pause':'resume',item.muted?'unmute':'mute','close'])card.append(button({pause:'Pausar',resume:'Retomar',mute:'Silenciar',unmute:'Reativar avisos',close:'Encerrar'}[action],()=>run(async()=>{await request('/monitors/'+item.id+'/control','POST',{revision:item.revision,action});await loadExtras();})));monitorPanel.append(card);}
  }catch(e){if(alive&&e.name!=='AbortError')errorText(e.message);}
 }
 function drawVoice(){
  voicePreview.hidden=voiceState==='idle';voicePreview.replaceChildren();if(voiceState==='idle'){mic.replaceChildren(microphone());mic.setAttribute('aria-label','Gravar mensagem de voz');mic.setAttribute('aria-pressed','false');syncComposer();return;}
  const label={requesting:'Aguardando permissão do microfone…',recording:'Gravando',stopping:'Finalizando gravação…',transcribing:'Transcrevendo…',ready:'Pronto para enviar · revise o texto abaixo',error:'Não foi possível transcrever. Você pode tentar novamente ou descartar.'}[voiceState];
  const status=node('div',undefined,'argws-record-status');status.setAttribute('role','status');status.append(node('span',label),node('time',voiceState==='recording'?elapsed(voiceStarted):voiceState==='transcribing'?elapsed(transcriptionStarted):voiceDuration));voicePreview.append(status);
  if(voiceState==='recording'){voicePreview.append(node('small','Ao concluir, o áudio será transcrito e o texto ficará pronto para revisar.'));const done=button('Concluir gravação',()=>stopRecording());done.className='primary';voicePreview.append(done);}
  if(voiceState==='error')voicePreview.append(button('Tentar transcrição novamente',()=>transcribeRecording(voiceEpoch)));
  if(voiceState!=='ready'){const discard=button('Descartar',()=>stopRecording(true));discard.setAttribute('aria-label','Descartar gravação');discard.dataset.allowBusy='1';voicePreview.append(discard);}
  mic.replaceChildren(voiceState==='recording'?document.createTextNode('■'):microphone());mic.setAttribute('aria-label',voiceState==='recording'?'Parar gravação':'Gravar mensagem de voz');mic.setAttribute('aria-pressed',String(voiceState==='recording'));voicePreview.dataset.state=voiceState;syncComposer();
 }
 function stopRecording(cancel=false){
  clearTimeout(recordTimer);
  if(cancel){++voiceEpoch;voiceRequest?.abort();recorded=null;voiceState='idle';}
  else if(recorder?.state==='recording'){voiceDuration=elapsed(voiceStarted);voiceState='stopping';}
  if(recorder?.state==='recording')recorder.stop();stream?.getTracks().forEach(t=>t.stop());stream=null;drawVoice();
 }
 async function transcribeRecording(epoch){
  if(!alive||epoch!==voiceEpoch||!recorded)return;voiceState='transcribing';transcriptionStarted=Date.now();voiceRequest=new AbortController();drawVoice();
  await run(async()=>{try{const form=new FormData();form.append('file',recorded,'gravacao');form.append('confirmed','true');
   const result=await request('/transcriptions','POST',form,{signal:voiceRequest.signal});if(!alive||epoch!==voiceEpoch)return;
   message.value=(message.value?message.value+'\n':'')+result.text;recorded=null;voiceState='ready';drawVoice();message.focus();
  }catch(e){if(alive&&epoch===voiceEpoch&&e.name!=='AbortError'){voiceState='error';drawVoice();throw e;}}},'Transcrevendo gravação…');
 }
 async function record(){
  if(voiceState==='recording'){stopRecording();return;}
  if(busy||!catalog?.ai?.voice_enabled||['requesting','stopping'].includes(voiceState))return;
  if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){errorText('Este navegador não oferece gravação de áudio. Você pode digitar a mensagem.');return;}
  const epoch=++voiceEpoch;voiceState='requesting';voiceStarted=0;recorded=null;drawVoice();
  try{
   const acquired=await navigator.mediaDevices.getUserMedia({audio:true});if(!alive||epoch!==voiceEpoch){acquired.getTracks().forEach(t=>t.stop());return;}stream=acquired;
   const type=['audio/webm;codecs=opus','audio/mp4','audio/ogg;codecs=opus'].find(t=>MediaRecorder.isTypeSupported(t));if(!type)throw Error('Formato de gravação não suportado neste navegador.');
   const chunks=[];let total=0;recorder=new MediaRecorder(stream,{mimeType:type});
   recorder.ondataavailable=e=>{if(epoch!==voiceEpoch||!e.data.size)return;total+=e.data.size;if(total>8000000){stopRecording(true);errorText('A gravação ultrapassou 8 MB. Grave uma mensagem menor.');}else chunks.push(e.data);};
   recorder.onerror=()=>{if(epoch===voiceEpoch){stopRecording(true);errorText('A gravação foi interrompida. Confira o microfone e tente novamente.');}};
   recorder.onstop=()=>{if(!alive||epoch!==voiceEpoch)return;recorded=new Blob(chunks,{type});void transcribeRecording(epoch);};
   recorder.start(250);voiceStarted=Date.now();voiceState='recording';drawVoice();recordTimer=setTimeout(()=>stopRecording(),120000);
  }catch(e){if(epoch===voiceEpoch){stopRecording(true);errorText(e.name==='NotAllowedError'?'Permita o microfone para gravar uma mensagem.':e.message);}}
 }
 const clock=setInterval(()=>{if(!alive)return;drawPending();if(transferState&&!transferState.finished)drawTransfer();const time=voicePreview.querySelector('time');if(time&&voiceState==='recording')time.textContent=elapsed(voiceStarted);if(time&&voiceState==='transcribing')time.textContent=elapsed(transcriptionStarted);if(activeTurn&&['queued','running'].includes(activeTurn.status)&&activeTurn.created_at)liveClock.textContent='Tempo de resposta · '+elapsed(activeTurn.created_at*1000);},250);
 function key(event){if(event.key==='Escape'&&options.close){event.preventDefault();options.close();}}
 function updateAI(ai){catalog.ai=ai;aiStatus.textContent=ai.error?'Serviço do assistente indisponível':ai.enabled&&ai.configured?'Modelo · '+ai.model:'Assistente aguardando configuração';mic.disabled=!ai.voice_enabled;mic.title=ai.voice_enabled?'Gravar mensagem de voz':'Ative a transcrição nas configurações de IA';shareLabel.hidden=!ai.allow_data;}
 document.addEventListener('keydown',key);
 run(async()=>{
  catalog=await request('/catalog');const ai=catalog.ai||{};updateAI(ai);
  windowControl?.identify(catalog.preference_key||catalog.installation||'local');
  if(ai.error)errorText(ai.error);choices.replaceChildren(node('option','Escolher uma operação'));choices.firstChild.value='';for(const operation of catalog.operations){const option=node('option',operation.title);option.value=operation.id;choices.append(option);}
  await refresh();message.focus();poll=setInterval(()=>{if(!root.querySelector('.argws-approval input:focus'))refresh().catch(e=>{if(alive&&e.name!=='AbortError')errorText(e.message);});},1000);
 },'Abrindo conversa…');
 return{destroy(){alive=false;abort.abort();clearInterval(poll);clearInterval(clock);windowControl?.destroy();stopRecording(true);recorded=null;document.removeEventListener('keydown',key);element.replaceChildren();}};
}
function transfer(url,options={}){
 return new Promise((resolve,reject)=>{
  if(new URL(url,location.href).origin!==location.origin){reject(Error('Destino de envio inválido.'));return;}
  const xhr=new XMLHttpRequest(),signal=options.signal;let ended=false;
  const finish=(fn,value)=>{if(ended)return;ended=true;signal?.removeEventListener('abort',cancel);fn(value);};
  const cancel=()=>{xhr.abort();finish(reject,new DOMException('Envio cancelado','AbortError'));};
  xhr.open(options.method||'POST',url);xhr.withCredentials=true;xhr.timeout=180000;
  for(const[key,value]of new Headers(options.headers||{}))xhr.setRequestHeader(key,value);
  xhr.upload.onprogress=event=>options.onUploadProgress?.({loaded:event.loaded,total:event.lengthComputable?event.total:null});
  xhr.onload=()=>{const headers=new Headers();for(const line of xhr.getAllResponseHeaders().trim().split(/[\r\n]+/)){const index=line.indexOf(':');if(index>0)headers.append(line.slice(0,index),line.slice(index+1).trim());}finish(resolve,new Response(xhr.status===204?null:xhr.responseText,{status:xhr.status,statusText:xhr.statusText,headers}));};
  xhr.onerror=()=>finish(reject,Error('A conexão foi interrompida durante o envio. Confira os anexos antes de tentar novamente.'));
  xhr.ontimeout=()=>finish(reject,Error('O envio não foi confirmado no prazo. Confira os anexos antes de tentar novamente.'));
  xhr.onabort=()=>finish(reject,new DOMException('Envio cancelado','AbortError'));
  if(signal?.aborted){cancel();return;}signal?.addEventListener('abort',cancel,{once:true});xhr.send(options.body);
 });
}
window.ARGWSOperator={version:'0.8.0',mount,transfer};
})();
