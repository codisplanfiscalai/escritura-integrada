<script setup>
import {onMounted,onUnmounted} from 'vue';
import {state} from '../lib/workspace.js';
const emit=defineEmits(['close']);
function key(event){if(event.key==='Escape')emit('close');}
onMounted(()=>document.addEventListener('keydown',key));
onUnmounted(()=>document.removeEventListener('keydown',key));
function reload(){if(!state.editor&&!state.confirm)window.location.reload();}
</script>
<template><Teleport to="body"><section class="assistant-load-error" role="dialog" aria-label="Assistente integrado" aria-modal="false">
  <h2>Não foi possível abrir o assistente</h2>
  <p role="alert">A aplicação pode ter sido atualizada. Conclua as edições abertas e recarregue para obter os arquivos atuais.</p>
  <button class="button primary" :disabled="!!state.editor||!!state.confirm" @click="reload">Recarregar aplicação</button>
  <button class="button" @click="emit('close')">Fechar</button>
</section></Teleport></template>
<style scoped>.assistant-load-error{position:fixed;right:1rem;bottom:5rem;z-index:2400;width:min(460px,calc(100vw - 2rem));padding:1.25rem;background:var(--surface,#f3f5f6);border:1px solid #d7dfe2;border-radius:1rem;box-shadow:0 8px 30px #172b3a26}.assistant-load-error h2{font-size:1rem}.assistant-load-error p{margin:1rem 0}.assistant-load-error button{margin-right:.5rem}</style>
