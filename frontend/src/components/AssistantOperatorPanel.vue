<script setup>
import {onMounted,onUnmounted,ref} from 'vue';
import {assistantAssets} from '../lib/assistant-assets.js';
import {api,company,state} from '../lib/workspace.js';
const emit=defineEmits(['close','settings']);
const root=ref(null),error=ref('');
const fixed={company:state.companyId,period:state.period,module:state.module,user:state.session.user.id,selection:state.contextPreferences.month?`${state.period.slice(0,4)}-${state.contextPreferences.month}`:'free'};
const controller=new AbortController();let panel;const previousFocus=document.activeElement;
const active=()=>!controller.signal.aborted&&fixed.company===state.companyId&&fixed.period===state.period&&fixed.module===state.module&&fixed.user===state.session?.user?.id&&fixed.selection===(state.contextPreferences.month?`${state.period.slice(0,4)}-${state.contextPreferences.month}`:'free')&&!state.contextBusy;
async function load(){
  await assistantAssets('operator');
}
onMounted(async()=>{try{await load();if(!active())return;panel=window.ARGWSOperator.mount(root.value,{
  contextLabel:`${company.value?.name||'Empresa'} · ${fixed.selection==='free'?`Competência livre · ${fixed.period.slice(0,4)}`:fixed.selection} · ${fixed.module}`,
  close:()=>emit('close'),
  docked:true,
  onSettings:state.session.user.role==='admin'?()=>emit('settings'):undefined,
  request:async(path,options)=>{if(!active())throw new DOMException('Contexto alterado','AbortError');const data=await api(`/companies/${fixed.company}/assistant/v2${path}`,{...options,signal:options.signal?AbortSignal.any([controller.signal,options.signal]):controller.signal,headers:{'X-Assistant-Period':fixed.period,'X-Assistant-Selection':fixed.selection}});if(!active())throw new DOMException('Contexto alterado','AbortError');return data;},
  download:async(path,name)=>{if(!active()||!path.startsWith(`/api/companies/${fixed.company}/assistant/v2/artifacts/`))throw Error('Link fora do contexto ativo.');const blob=await api(path.slice(4),{headers:{'X-Assistant-Period':fixed.period,'X-Assistant-Selection':fixed.selection},responseType:'blob',signal:controller.signal});if(!active())return;const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();URL.revokeObjectURL(url);}
});
const dialog=root.value.querySelector('.argws-operator');
dialog.setAttribute('role','dialog');dialog.setAttribute('aria-label','Assistente integrado');dialog.setAttribute('aria-modal','false');
}catch(exc){if(active())error.value=exc.message;}});
onUnmounted(()=>{controller.abort();panel?.destroy();if(previousFocus?.isConnected)previousFocus.focus();});
</script>
<template><Teleport to="body"><div><div v-if="error" class="argws-operator argws-dock" role="dialog" aria-label="Assistente integrado" aria-modal="false"><p role="alert">{{error}}</p><button @click="emit('close')">Fechar assistente</button></div><div ref="root"></div></div></Teleport></template>
