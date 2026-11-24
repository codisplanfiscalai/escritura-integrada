<script setup lang="ts">
import { ref, computed, watch, onDeactivated, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import BasePage from '../components/base/BasePage.vue'
import BaseSectionCard from '../components/base/BaseSectionCard.vue'
import FolderPicker from '../components/FolderPicker.vue'
import {
  snapshot,
  invoke,
  refresh,
  cnpj,
  pathLabel,
  type Config,
} from '../services/agent'

const router = useRouter()
const saved = computed(() => snapshot.value?.config)
const form = ref<Config>(blank())
const step = ref(0),
  busy = ref(false),
  error = ref('')
const loginStart = ref(true)
const steps = ['Servidor e empresa', 'Pastas autorizadas', 'Conferência']
function blank(): Config {
  return {
    url: '',
    company: 0,
    est: '',
    env: 'piloto-producao-restrita',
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
      form.value.est = await invoke<string>('verify_binding', {
        config: { ...form.value, est: saved.value?.est || '' },
      })
      step.value++
    } else if (step.value === 1) {
      if (!form.value.dirs.length)
        throw Error('Selecione ao menos uma pasta autorizada.')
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
function cancel() {
  if (!busy.value) {
    reset()
    router.push('/')
  }
}
</script>
<template>
  <BasePage title="Pareamento" eyebrow="Configuração" icon="plug">
    <BaseSectionCard
      :title="saved ? 'Vínculo desta instalação' : 'Vincular ao Escritura'"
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
            >URL HTTPS do Escritura<input
              v-model.trim="form.url"
              type="url"
              placeholder="https://escriture.suaempresa.com.br"
              required
              :readonly="!!saved"
          /></label>
          <div class="sync-pair-fields">
            <label
              >Código interno da empresa<input
                v-model.number="form.company"
                required
                type="number"
                min="1"
                step="1"
                :readonly="!!saved" /></label
            ><label
              >Ambiente<select v-model="form.env" :disabled="!!saved">
                <option value="piloto-producao-restrita">
                  Produção restrita
                </option>
                <option value="beta-producao">Beta de produção</option>
              </select></label
            >
          </div>
          <label
            >{{
              saved
                ? 'Renovar credencial de integração'
                : 'Credencial de integração'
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
        <FolderPicker v-else-if="step === 1" v-model="form.dirs" />
        <dl v-else class="sync-kv">
          <dt>Servidor</dt>
          <dd>{{ form.url }}</dd>
          <dt>Empresa</dt>
          <dd>{{ form.company }}</dd>
          <dt>CNPJ autorizado pelo Escritura</dt>
          <dd>{{ cnpj(form.est) }}</dd>
          <dt>Ambiente</dt>
          <dd>
            {{
              form.env === 'beta-producao'
                ? 'Beta de produção'
                : 'Produção restrita'
            }}
          </dd>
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
            @click="
              step--
              error = ''
            "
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
                    : 'Concluir pareamento'
            }}
          </button>
        </div>
      </form>
    </BaseSectionCard>
  </BasePage>
</template>
