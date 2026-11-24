<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from 'vue'
import AppStartupSplash from './components/AppStartupSplash.vue'
import AppDialogHost from './components/base/AppDialogHost.vue'
import { refresh, failure, invoke } from './services/agent'
const loading = ref(true)
let timer: number | undefined
onMounted(async () => {
  await refresh()
  loading.value = false
  await invoke('frontend_ready').catch((e) => {
    failure.value = String(e)
  })
  timer = window.setInterval(refresh, 3000)
})
onBeforeUnmount(() => window.clearInterval(timer))
</script>
<template>
  <router-view /><AppDialogHost />
  <div v-if="failure" role="alert" class="startup-recovery-banner">
    {{ failure }}
    <button class="secondary" @click="refresh">Tentar novamente</button>
  </div>
  <AppStartupSplash
    v-if="loading"
    class="startup-splash-overlay"
    :progress="35"
    message="Abrindo fila local"
    detail="Recuperando o pareamento e os recibos"
  />
</template>
