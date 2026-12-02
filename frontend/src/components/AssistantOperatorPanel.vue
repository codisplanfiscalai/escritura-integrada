<script setup>
import {onMounted,onUnmounted,ref} from 'vue';
import BaseModal from './BaseModal.vue';
import {api,company,state} from '../lib/workspace.js';
const emit=defineEmits(['close']);
const root=ref(null),error=ref('');
const fixed={company:state.companyId,period:state.period,module:state.module,user:state.session.user.id};
const controller=new AbortController();let panel;
const active=()=>!controller.signal.aborted&&fixed.company===state.companyId&&fixed.period===state.period&&fixed.module===state.module&&fixed.user===state.session?.user?.id&&!state.contextBusy;
async function load(){
  if(!document.querySelector('link[data-assistant-style]')){const style=document.createElement('link');style.rel='stylesheet';style.href='/assistant-assets/operator.css';style.dataset.assistantStyle='1';document.head.append(style);}
  if(!window.ARGWSOperator)await new Promise((resolve,reject)=>{const script=document.createElement('script');script.src='/assistant-assets/operator.js';script.onload=resolve;script.onerror=()=>reject(new Error('O painel está indisponível. Os módulos nativos continuam disponíveis.'));document.head.append(script);});
}
onMounted(async()=>{try{await load();if(!active())return;panel=window.ARGWSOperator.mount(root.value,{
  contextLabel:`${company.value?.name||'Empresa'} · ${fixed.period} · ${fixed.module}`,
  close:()=>emit('close'),
  request:async(path,options)=>{if(!active())throw new DOMException('Contexto alterado','AbortError');const data=await api(`/companies/${fixed.company}/assistant/v2${path}`,{...options,signal:controller.signal,headers:{'X-Assistant-Period':fixed.period}});if(!active())throw new DOMException('Contexto alterado','AbortError');return data;},
  download:async(path,name)=>{if(!active()||!path.startsWith(`/api/companies/${fixed.company}/assistant/v2/artifacts/`))throw Error('Link fora do contexto ativo.');const blob=await api(path.slice(4),{headers:{'X-Assistant-Period':fixed.period},responseType:'blob',signal:controller.signal});if(!active())return;const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();URL.revokeObjectURL(url);}
});}catch(exc){if(active())error.value=exc.message;}});
onUnmounted(()=>{controller.abort();panel?.destroy();});
</script>
<template><BaseModal title="Assistente integrado" size="wide" @close="emit('close')"><p v-if="error" role="alert">{{error}}</p><div ref="root"></div></BaseModal></template>
