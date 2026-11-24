<script setup lang="ts">
import { ref, computed, watch, onDeactivated, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import BasePage from '../../../components/base/BasePage.vue'
import BaseSectionCard from '../../../components/base/BaseSectionCard.vue'
import FolderPicker from '../components/FolderPicker.vue'
import {
  snapshot,
  invoke,
  refresh,
  cnpj,
  pathLabel,
  type Config,
} from '../agent'

const router = useRouter()
const saved = computed(() => snapshot.value?.config)
const form = ref<Config>(blank())
const step = ref(0),
  busy = ref(false),
  error = ref('')
const loginStart = ref(true),
  companyName = ref('')
const steps = ['URL e token', 'Pastas autorizadas', 'Conferência']
function blank(): Config {
  return {
    url: '',
    company: 0,
    est: '',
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
      }>('verify_binding', { config: form.value })
      form.value.est = binding.establishment
      form.value.company = binding.company_id
      companyName.value = binding.company_name
      step.value++
    } else if (step.value === 1) {
      step.value++
    } else {
      const wasPaired = !!saved.value
      await invoke('configure', { config: form.value })
      if (!wasPaired)
        await invoke('session_startup', { enable: loginStart.value })
      form.value.token = ''
      await refresh()
      await router.push('/')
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
    router.push('/')
  }
}
</script>
<template>
  <BasePage class="sync-module" title="Conexão com o Escritura" eyebrow="Configuração" icon="plug">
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
        <div v-else-if="step === 1">
          <FolderPicker v-model="form.dirs" />
          <p class="muted">
            Para receber somente por API ou webhook, avance sem selecionar
            pastas.
          </p>
        </div>
        <dl v-else class="sync-kv">
          <dt>Servidor</dt>
          <dd>{{ form.url }}</dd>
          <dt>Empresa</dt>
          <dd>{{ companyName || snapshot?.company_name }}</dd>
          <dt>CNPJ autorizado pelo Escritura</dt>
          <dd>{{ cnpj(form.est) }}</dd>
          <dt>Pastas</dt>
          <dd>
            <div v-for="p in form.dirs" :key="p">{{ pathLabel(p) }}</div>
          </dd>
        </dl>
        <label v-if="step === 2 && !saved" class="sync-check"
          ><input v-model="loginStart" type="checkbox" />Sincronizar ao entrar
          no computador</label
        >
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
                  : step === 1
                    ? 'Avançar'
                    : 'Concluir configuração'
            }}
          </button>
        </div>
      </form>
    </BaseSectionCard>
  </BasePage>
</template>
