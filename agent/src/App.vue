<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { listen, type UnlistenFn } from '@tauri-apps/api/event'
import LoginPage from './pages/LoginPage.vue'
import AppStartupSplash from './components/AppStartupSplash.vue'
import AppDialogHost from './components/base/AppDialogHost.vue'
import {
  refresh,
  failure,
  invoke,
  session,
  user,
  snapshot,
  lock,
} from './services/agent'
import { visibleMenuItems } from './config/navigation'
const loading = ref(true),
  ready = ref(false),
  router = useRouter(),
  route = useRoute()
let timer = 0,
  off: UnlistenFn | undefined
async function enter() {
  await refresh()
  if (user.value?.admin && !snapshot.value?.config)
    await router.replace('/conexao')
  else if (!visibleMenuItems().some((i) => i.route === route.path))
    await router.replace('/')
  ready.value = !!user.value
}
async function boot() {
  loading.value = true
  failure.value = ''
  try {
    await session()
    if (user.value) await enter()
  } catch (e) {
    failure.value = String(e)
  } finally {
    loading.value = false
  }
}
onMounted(async () => {
  await boot()
  await invoke('frontend_ready')
  off = await listen('session-locked', () => lock(false))
  timer = window.setInterval(async () => {
    if (user.value) {
      await session().catch(() => lock(false))
      if (user.value) await refresh()
    }
  }, 3000)
})
watch(
  () => user.value?.login,
  async (login, prior) => {
    ready.value = false
    if (login && login !== prior) await enter()
  },
)
onBeforeUnmount(() => {
  clearInterval(timer)
  off?.()
})
watch(
  () => [route.path, user.value?.login, snapshot.value?.local_analytics],
  () => {
    if (
      user.value &&
      snapshot.value &&
      !visibleMenuItems().some((i) => i.route === route.path)
    )
      void router.replace('/')
  },
)
</script>
<template>
  <AppStartupSplash
    v-if="loading"
    :progress="45"
    message="Abrindo Escritura Sync"
    detail="Verificando a sessão local"
  />
  <LoginPage v-else-if="!user" />
  <template v-else-if="ready"
    ><router-view :key="user.login" /><AppDialogHost
  /></template>
  <AppStartupSplash
    v-else
    :progress="75"
    message="Abrindo sessão"
    detail="Carregando a instalação"
  />
  <div v-if="failure" role="alert" class="startup-recovery-banner">
    {{ failure }}
    <button class="secondary" @click="boot">Tentar novamente</button>
  </div>
</template>
