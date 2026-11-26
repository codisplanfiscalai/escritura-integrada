<script setup lang="ts">
import { computed, onActivated, onDeactivated, ref } from 'vue'
import BasePage from '../../../components/base/BasePage.vue'
import BaseSectionCard from '../../../components/base/BaseSectionCard.vue'
import { useSessionStore } from '../../../stores/session'
import { date, invoke, refresh, snapshot } from '../agent'
import { desktopAgent } from '../navigation'

type Service = { installed: boolean; running: boolean; status: string; account?: string }
type Action = 'status' | 'install' | 'start' | 'stop' | 'restart'
const session=useSessionStore()
const windows=desktopAgent() && /Windows/i.test(navigator.userAgent)
const service=ref<Service | null>(null), busy=ref(false), error=ref('')
const controls=computed(()=>session.can('config:manage'))
let generation=0, timer:number | undefined

async function update(action:Action = 'status') {
  if(!windows || busy.value)return
  const request=++generation
  busy.value=true
  error.value=''
  try {
    const value=await invoke<Service>(`app_service_${action}`)
    if(request===generation)service.value=value
    if(session.can('sync:view'))await refresh()
  } catch(reason) {
    if(request===generation){service.value=null;error.value=String(reason)}
  } finally {
    if(request===generation)busy.value=false
  }
}
onActivated(()=>{
  if(!windows)return
  void update()
  timer=window.setInterval(update,15000)
})
onDeactivated(()=>{
  generation++
  window.clearInterval(timer)
  busy.value=false
})
</script>

<template>
  <BasePage title="Serviço Windows" icon="activity">
    <p v-if="!windows">Disponível na instalação desktop do Windows.</p>
    <p v-else-if="error" role="alert">{{ error }}</p>
    <BaseSectionCard v-if="windows" title="EscrituraSync">
      <dl class="sync-kv">
        <dt>Estado no Gerenciador de Serviços</dt><dd>{{ service?.status || 'Aguardando consulta' }}</dd>
        <dt>Conta do serviço</dt><dd>{{ service?.account || '—' }}</dd>
        <dt>Último sinal do monitor deste perfil</dt><dd>{{ date(snapshot?.heartbeat) }}</dd>
      </dl>
      <p>A bandeja controla a janela deste usuário. O serviço Windows é executado pelo sistema na conta indicada.</p>
      <div class="sync-actions">
        <button class="secondary" :disabled="busy" @click="update()">Atualizar</button>
        <template v-if="controls && service">
          <button v-if="!service.installed" class="primary" :disabled="busy" @click="update('install')">Instalar serviço</button>
          <button v-if="service.installed && !service.running" class="primary" :disabled="busy" @click="update('start')">Iniciar</button>
          <button v-if="service.running" class="secondary" :disabled="busy" @click="update('stop')">Parar</button>
          <button v-if="service.running" class="secondary" :disabled="busy" @click="update('restart')">Reiniciar</button>
        </template>
      </div>
    </BaseSectionCard>
  </BasePage>
</template>
