<script setup lang="ts">
import { ref } from 'vue'
import BasePage from '../../../components/base/BasePage.vue'
import BaseSectionCard from '../../../components/base/BaseSectionCard.vue'
import { snapshot, invoke } from '../agent'
const props = defineProps<{ companyId: number }>()
const fingerprint = ref(''),
  message = ref(''),
  busy = ref(false)
async function run(op: 'key' | 'update') {
  busy.value = true
  try {
    message.value =
      op === 'key'
        ? await invoke<string>('enroll_update_key', {
            companyId: props.companyId,
            fingerprint: fingerprint.value.trim(),
          })
        : await invoke<string>('install_update', { companyId: props.companyId })
  } catch (e) {
    message.value = String(e)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <BasePage class="sync-module" title="Atualizações" eyebrow="Manutenção" icon="shield">
    <BaseSectionCard title="Instalar pacote assinado"
      ><p>
        Versão em execução <strong>{{ snapshot?.version || '—' }}</strong
        >. Selecione o executável desta plataforma e o manifesto assinado pelo
        distribuidor. O serviço verifica a assinatura e a integridade antes de
        retomar a fila.
      </p>
      <button class="primary" :disabled="busy" @click="run('update')">
        Selecionar atualização
      </button></BaseSectionCard
    >
    <BaseSectionCard title="Chave pública do distribuidor"
      ><form class="sync-form" @submit.prevent="run('key')">
        <label
          >Impressão digital SHA-256<input
            v-model="fingerprint"
            required
            pattern="[A-Fa-f0-9]{64}"
            minlength="64"
            maxlength="64"
            placeholder="64 caracteres hexadecimais fornecidos pelo escritório"
        /></label>
        <div>
          <button class="secondary" :disabled="busy">
            Conferir e cadastrar chave
          </button>
        </div>
      </form></BaseSectionCard
    >
    <p v-if="message" class="sync-feedback" role="status">{{ message }}</p>
  </BasePage>
</template>
