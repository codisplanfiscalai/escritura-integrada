<script setup lang="ts">
import { ref, computed, watch, onDeactivated, onBeforeUnmount } from 'vue'


import BaseSectionCard from '../../../components/base/BaseSectionCard.vue'
import {
  snapshot,
  invoke,
  refresh,
  cnpj,
  type Config,
} from '../agent'

const props = defineProps<{ companyId: number; establishment: string; savedConfig: Config | null }>()
const emit = defineEmits<{ paired: [] }>()
const saved = computed(() => props.savedConfig)
const form = ref<Config>(blank())
const step = ref(0),
  busy = ref(false),
  error = ref('')
const companyName = ref(''),
  message = ref('')
const steps = ['URL e token', 'Conferência']
function blank(): Config {
  return {
    url: '',
    company: 0,
    est: props.establishment,
    token: '',
    dirs: [],
  }
}
function reset() {
  form.value = saved.value
    ? { ...saved.value, token: '', dirs: [...saved.value.dirs] }
    : blank()
  step.value = 0
  error.value = ''
}
watch(() => saved.value?.est, reset, { immediate: true })
onDeactivated(reset)
onBeforeUnmount(() => {
  form.value.token = ''
})
async function advance() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (step.value === 0) {
      const binding = await invoke<{
        company_name: string
        company_id: number
        establishment: string
      }>('verify_binding', { companyId: props.companyId, config: form.value })
      form.value.est = binding.establishment
      form.value.company = binding.company_id
      companyName.value = binding.company_name
      step.value++

    } else {
      await invoke('configure', { companyId: props.companyId, config: form.value })
      form.value.token = ''
      await refresh()
      reset()
      message.value = 'Vínculo salvo para este estabelecimento.'
      emit('paired')
    }
  } catch (e) {
    error.value = String(e)
  } finally {
    busy.value = false
  }
}
function back() {
  step.value--
  error.value = ''
}
function cancel() {
  if (!busy.value) {
    reset()
    message.value = ''
  }
}
</script>
<template>
  <div class="sync-module">
    <p v-if="message" role="status">{{ message }}</p>
    <BaseSectionCard
      :title="saved ? 'Vínculo desta instalação' : 'Configurar a conexão'"
    >
      <ol class="sync-steps">
        <li
          v-for="(title, i) in steps"
          :key="title"
          :class="{ current: i === step, done: i < step }"
          :aria-current="i === step ? 'step' : undefined"
        >
          {{ i + 1 }}. {{ title }}
        </li>
      </ol>
      <form
        class="sync-form"
        @submit.prevent="advance"
        @keydown.esc.prevent="cancel"
      >
        <template v-if="step === 0">
          <label
            >URL da API do Escritura<input
              v-model.trim="form.url"
              type="url"
              placeholder="https://escriture.suaempresa.com.br/integrations/v1/sync"
              required
              :readonly="!!saved"
          /></label>
          <label
            >{{
              saved
                ? 'Substituir token da instalação'
                : 'Token emitido no cadastro da empresa'
            }}<input
              v-model="form.token"
              type="password"
              autocomplete="off"
              :required="!saved"
              :placeholder="
                saved ? 'Deixe em branco para usar a credencial salva' : ''
              "
          /></label>
        </template>
        <dl v-else class="sync-kv">
          <dt>Servidor</dt>
          <dd>{{ form.url }}</dd>
          <dt>Empresa</dt>
          <dd>{{ companyName || snapshot?.company_name }}</dd>
          <dt>CNPJ autorizado pelo Escritura</dt>
          <dd>{{ cnpj(form.est) }}</dd>
        </dl>
        <p v-if="error" class="sync-feedback error" role="alert">{{ error }}</p>
        <div class="actions">
          <button
            class="secondary"
            type="button"
            :disabled="busy"
            @click="cancel"
          >
            Cancelar</button
          ><button
            v-if="step > 0"
            class="secondary"
            type="button"
            :disabled="busy"
            @click="back"
          >
            Voltar</button
          ><button class="primary" :disabled="busy">
            {{
              busy
                ? 'Aguarde…'
                : step === 0
                  ? 'Verificar e avançar'
                  : 'Concluir configuração'
            }}
          </button>
        </div>
      </form>
    </BaseSectionCard>
  </div>
</template>
