<script setup>
import {ref,onMounted,onUnmounted,watch,defineAsyncComponent} from 'vue';
import {api,state} from '../lib/workspace.js';
import {assistantAssets} from '../lib/assistant-assets.js';
const LegacyPanel=defineAsyncComponent(()=>import('../components/AssistantCorePanel.vue'));
const legacyOpen=ref(false);
watch(()=>[state.companyId,state.period,state.module,state.session?.user?.id],()=>{legacyOpen.value=false;});
const root=ref(null),error=ref('');let view,alive=true;const abort=new AbortController();
onMounted(async()=>{if(state.session?.user?.role!=='admin'){error.value='Somente o administrador pode configurar o assistente.';return;}try{await assistantAssets('settings');if(!alive)return;view=window.ARGWSSettings.mount(root.value,{request:options=>api('/system/assistant/settings',{...options,signal:abort.signal}),models:options=>api('/system/assistant/models',{...options,signal:abort.signal})});}catch(e){if(alive)error.value=e.message;}});
onUnmounted(()=>{alive=false;abort.abort();view?.destroy();});
</script>
<template><section class="view"><div class="view-heading"><div><div class="eyebrow">SISTEMA</div><h1>Configurações do assistente</h1><p>IA e privacidade desta instalação.</p></div></div><div class="panel"><div class="panel-body"><p v-if="error" role="alert">{{error}}</p><div ref="root"></div></div></div><details v-if="state.session?.assistant_enabled"><summary>Compatibilidade da integração v1</summary><p>Acesso à integração anterior para instalações que ainda a utilizam.</p><button class="button" :disabled="!state.companyId || state.contextBusy" @click="legacyOpen=true">Abrir integração v1</button></details><LegacyPanel v-if="legacyOpen" @close="legacyOpen=false"/></section></template>
