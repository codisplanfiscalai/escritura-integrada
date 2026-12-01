<script setup lang="ts">
import { ref } from 'vue'
import BaseSectionCard from '../../../components/base/BaseSectionCard.vue'
import DiagnosticsPage from './DiagnosticsPage.vue'
import { command, date, pathLabel, snapshot, user } from '../agent'
import { companyLocation, syncLocation } from '../navigation'
import { useSessionStore } from '../../../stores/session'

const session = useSessionStore()
const busy = ref(false), feedback = ref(''), error = ref('')
async function control(action: 'scan' | 'pause' | 'resume') {
  if (busy.value || !user.value?.admin || !snapshot.value?.config) return
  busy.value = true
  feedback.value = ''
  error.value = ''
  try {
    await command(action)
    feedback.value = {scan:'Varredura solicitada ao serviço.',pause:'Monitor pausado.',resume:'Monitor retomado.'}[action]
  } catch (e) {
    error.value = String(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="sync-module">
    <DiagnosticsPage/>
    <BaseSectionCard title="Captura de arquivos">
      <div class="actions">
        <template v-if="snapshot?.config && user?.admin">
          <button class="primary" :disabled="busy || snapshot.paused || !snapshot.worker_running" @click="control('scan')">Varrer pastas agora</button>
          <button class="secondary" :disabled="busy" @click="control(snapshot.paused ? 'resume' : 'pause')">{{ snapshot.paused ? 'Retomar monitor' : 'Pausar monitor' }}</button>
        </template>
        <RouterLink v-if="user?.admin && session.can('empresas:view')" :to="companyLocation(snapshot?.config ? 'pastas' : 'conexao')">{{ snapshot?.config ? 'Configurar pastas por empresa' : 'Vincular empresa ao Escriture' }}</RouterLink>
        <RouterLink :to="syncLocation('arquivos')">Abrir fila e recibos</RouterLink>
      </div>
      <p v-if="feedback" role="status">{{ feedback }}</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <div v-if="snapshot?.folders.length" class="sync-table-wrap">
        <table class="sync-table">
          <thead><tr><th>Pasta</th><th>Última varredura</th><th>Novos na fila</th><th>Situação</th></tr></thead>
          <tbody><tr v-for="folder in snapshot.folders" :key="folder.path">
            <td>{{ pathLabel(folder.path) }}</td><td>{{ date(folder.checked) }}</td>
            <td>{{ folder.checked ? folder.added : '—' }}</td>
            <td>{{ folder.detail || (folder.checked ? 'Verificada' : 'Aguardando varredura') }}</td>
          </tr></tbody>
        </table>
      </div>
      <p v-else-if="snapshot?.config">Nenhuma pasta monitorada registrada.</p>
    </BaseSectionCard>
  </div>
</template>
