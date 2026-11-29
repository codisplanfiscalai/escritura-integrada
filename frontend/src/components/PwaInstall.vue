<script setup>
import {ref} from 'vue';
import {identity} from '../lib/installation-identity.js';
import {canInstall,standalone,promptInstallation} from '../lib/pwa.js';
import Icon from './Icon.vue';
defineProps({compact:Boolean});
const help = ref(false);
async function install() {
  if (help.value) { help.value = false; return; }
  try { help.value = !await promptInstallation(); }
  catch { help.value = true; }
}
</script>

<template>
  <div v-if="canInstall&&!standalone" class="pwa-install">
    <button class="button small" type="button" @click="install" :aria-expanded="help" :title="'Instalar '+identity.short_name" :aria-label="'Instalar '+identity.short_name"><Icon v-if="compact" name="download" :size="16"/><template v-else>Instalar {{identity.short_name}}</template></button>
    <p v-if="help" class="pwa-install-help" role="status">No navegador, procure <strong>Instalar aplicativo</strong>. No Safari do iPhone/iPad, use <strong>Compartilhar → Adicionar à Tela de Início</strong>.</p>
  </div>
</template>
