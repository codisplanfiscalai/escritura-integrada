<script setup lang="ts">
import { ref, onMounted } from 'vue'
import BasePage from '../../../components/base/BasePage.vue'
import BaseSectionCard from '../../../components/base/BaseSectionCard.vue'
import {
  snapshot,
  workerLabel,
  networkLabel,
  date,
  invoke,
  cnpj,
} from '../agent'
const result = ref(''),
  busy = ref(false)
const loginStart = ref(false),
  startupMessage = ref('')
onMounted(async () => {
  try {
    loginStart.value = await invoke<boolean>('session_startup')
  } catch (e) {
    startupMessage.value = String(e)
  }
})
async function changeStart() {
  try {
    loginStart.value = await invoke<boolean>('session_startup', {
      enable: !loginStart.value,
    })
    startupMessage.value = 'Preferência salva.'
  } catch (e) {
    startupMessage.value = String(e)
  }
}
async function verify() {
  const config = snapshot.value?.config
  if (!config) return
  busy.value = true
  try {
    const {establishment:est} = await invoke<{establishment:string}>('verify_binding', { config })
    result.value = 'Credencial aceita para o CNPJ ' + cnpj(est) + '.'
  } catch (e) {
    result.value = String(e)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <BasePage class="sync-module" title="Diagnóstico" eyebrow="Operação" icon="activity">
    <div v-if="snapshot" class="sync-dashboard-grid">
      <BaseSectionCard title="Monitor local"
        ><dl class="sync-kv">
          <dt>Versão instalada</dt>
          <dd>{{ snapshot.version }}</dd>
          <dt>Processo de sincronização</dt>
          <dd>{{ workerLabel }}</dd>
          <dt>PID do monitor</dt>
          <dd>{{ snapshot.worker_running ? snapshot.worker_pid : '—' }}</dd>
          <dt>Último sinal do processo</dt>
          <dd>{{ date(snapshot.heartbeat) }}</dd>
          <dt>Última varredura</dt>
          <dd>{{ date(snapshot.scanned) }}</dd>
          <dt>Arquivos conhecidos</dt>
          <dd>{{ snapshot.counts.total }}</dd>
        </dl>
        <label class="sync-check"
          ><input
            type="checkbox"
            :checked="loginStart"
            @change="changeStart"
          />Sincronizar ao entrar no computador</label
        >
        <p v-if="startupMessage" role="status">
          {{ startupMessage }}
        </p></BaseSectionCard
      >
      <BaseSectionCard title="Integração com o Escritura"
        ><dl class="sync-kv">
          <dt>Servidor</dt>
          <dd>{{ snapshot.config?.url || 'Conexão pendente' }}</dd>
          <dt>CNPJ autorizado</dt>
          <dd>{{ cnpj(snapshot.config?.est || '—') }}</dd>
          <dt>Comunicação</dt>
          <dd>{{ networkLabel(snapshot.net) }}</dd>
          <dt>Último contato</dt>
          <dd>{{ date(snapshot.contact) }}</dd>
          <dt>Retomar a partir de</dt>
          <dd>
            {{
              snapshot.net_until > Date.now() / 1000
                ? date(snapshot.net_until)
                : 'Disponível'
            }}
          </dd>
        </dl>
        <button
          class="secondary"
          :disabled="
            busy || !snapshot.config || snapshot.net_until > Date.now() / 1000
          "
          @click="verify"
        >
          {{ busy ? 'Verificando…' : 'Testar conexão' }}
        </button>
        <p v-if="result" role="status">{{ result }}</p></BaseSectionCard
      >
    </div>
  </BasePage>
</template>
