<script setup>
import {ref} from 'vue';
import {identity} from '../lib/installation-identity.js';
import {canInstall,standalone,promptInstallation} from '../lib/pwa.js';
const help = ref(false);
async function install() {
  if (help.value) { help.value = false; return; }
  try { help.value = !await promptInstallation(); }
  catch { help.value = true; }
}
</script>

<template>
  <div v-if="canInstall&&!standalone" class="pwa-install">
    <button class="button small" type="button" @click="install" :aria-expanded="help">Instalar {{identity.short_name}}</button>
    <p v-if="help" class="pwa-install-help" role="status">No navegador, procure <strong>Instalar aplicativo</strong>. No Safari do iPhone/iPad, use <strong>Compartilhar → Adicionar à Tela de Início</strong>.</p>
  </div>
</template>
