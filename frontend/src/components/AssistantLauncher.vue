<script setup>
import {ref,onMounted,onUnmounted,watch} from 'vue';
import {assistantAssets} from '../lib/assistant-assets.js';
const props=defineProps({user:{type:[String,Number],required:true},disabled:Boolean,expanded:Boolean});
const emit=defineEmits(['toggle']);const root=ref(null),error=ref('');let launcher,alive=true;
onMounted(async()=>{try{await assistantAssets('launcher');if(!alive)return;launcher=window.ARGWSLauncher.mount(root.value,{key:'escriture:'+props.user,toggle:()=>emit('toggle')});launcher.update(props.disabled,props.expanded);}catch(e){if(alive)error.value=e.message;}});
watch(()=>[props.disabled,props.expanded],()=>launcher?.update(props.disabled,props.expanded));
onUnmounted(()=>{alive=false;launcher?.destroy();});
</script>
<template><div ref="root"></div><button v-if="error" class="button assistant-launcher" :disabled="disabled" :title="error" aria-label="Abrir assistente" @click="emit('toggle')">Assistente</button></template>
