<script setup lang="ts">
import { computed, onMounted, onDeactivated, ref, watch } from 'vue'
import BasePage from '../../../components/base/BasePage.vue'
import BaseSectionCard from '../../../components/base/BaseSectionCard.vue'
import { invoke } from '../agent'
const props = defineProps<{ sources: boolean; companyId: number }>()
type Source = { id: number; name: string; channel: string; active: boolean }
type Options = {
  api: boolean
  webhook: boolean
  port: number
  interval: number
  extensions: string
  listener: string
  sources: Source[]
}
const config = ref<Options | null>(null),
  session = ref(false),
  service = ref(false),
  busy = ref(false),
  msg = ref(''),
  secret = ref(''),
  name = ref(''),
  channel = ref('api'),
  confirm = ref('')
const base = computed(() => 'http://127.0.0.1:' + config.value?.port)
async function task(f: () => Promise<void>) {
  busy.value = true
  msg.value = ''
  try {
    await f()
  } catch (e) {
    msg.value = String(e)
  } finally {
    busy.value = false
  }
}
async function load() {
  config.value = await invoke<Options>('local_settings', { companyId: props.companyId })
  if (!props.sources) {
    ;[session.value, service.value] = await Promise.all([
      invoke<boolean>('session_startup', { companyId: props.companyId }),
      invoke<boolean>('native_service', { companyId: props.companyId }),
    ])
  }
}
onMounted(() => task(load))
onDeactivated(() => { secret.value = ""; confirm.value = "" })
watch(
  () => props.sources,
  () => {
    secret.value = ''
    confirm.value = ''
    task(load)
  },
)
function save() {
  return task(async () => {
    config.value = await invoke('local_settings', { companyId: props.companyId, section: props.sources ? "sources" : "monitor", options: config.value })
    msg.value = 'Parâmetros salvos.'
  })
}
function startup(which: string, enable: boolean) {
  return task(async () => {
    if (which === 'service')
      service.value = await invoke('native_service', { companyId: props.companyId, enable })
    else session.value = await invoke('session_startup', { companyId: props.companyId, enable })
    msg.value = 'Inicialização atualizada.'
  })
}
function issue(action: string, id: number | null = null) {
  return task(async () => {
    secret.value = ''
    const result = await invoke<{ token?: string }>('source_token', {
      companyId: props.companyId,
      action,
      id,
      name: name.value,
      channel: channel.value,
    })
    secret.value = result.token || ''
    confirm.value = ''
    name.value = ''
    await load()
  })
}
</script>
<template>
  <BasePage class="sync-module"
    :title="sources ? 'API, webhook e WebSocket' : 'Inicialização e serviço'"
    eyebrow="Configuração"
    :icon="sources ? 'plug' : 'settings'"
  >
    <p v-if="msg" role="status" class="sync-feedback">{{ msg }}</p>
    <template v-if="config"
      ><BaseSectionCard v-if="!sources" title="Execução do agente"
        ><div class="sync-form">
          <label class="sync-check"
            ><input
              type="checkbox"
              :checked="session"
              :disabled="busy"
              @change="
                startup('session', ($event.target as HTMLInputElement).checked)
              "
            />Iniciar o monitor ao entrar no computador</label
          >
          <label class="sync-check"
            ><input
              type="checkbox"
              :checked="service"
              :disabled="busy"
              @change="
                startup('service', ($event.target as HTMLInputElement).checked)
              "
            />Executar como serviço do sistema</label
          >
          <p class="muted">
            O serviço continua com o painel fechado e usa a conta configurada no
            computador. O sistema pode solicitar autorização para instalá-lo.
          </p>
        </div></BaseSectionCard
      >
      <BaseSectionCard
        :title="sources ? 'Recepção neste computador' : 'Monitor de pastas'"
        ><form class="sync-form" @submit.prevent="save">
          <template v-if="sources"
            ><label class="sync-check"
              ><input type="checkbox" v-model="config.api" />Habilitar API
              local</label
            >
            <label class="sync-check"
              ><input type="checkbox" v-model="config.webhook" />Habilitar
              webhook local</label
            >
            <label
              >Porta local<input
                v-model.number="config.port"
                type="number"
                min="1024"
                max="65535"
                required
            /></label>
            <div class="sync-kv">
              <strong>Estado do receptor</strong>
              {{ config.listener || 'Desativado' }}
              <button type="button" class="secondary" @click="task(load)">
                Atualizar
              </button>
            </div></template
          >
          <template v-else
            ><label
              >Intervalo de varredura em segundos<input
                type="number"
                v-model.number="config.interval"
                min="3"
                max="3600"
            /></label>
            <label
              >Extensões monitoradas<input
                v-model.trim="config.extensions"
                placeholder="xml,txt,zip"
                required
            /></label>
            <p class="muted">
              Separe por vírgulas. Use * para coletar todos os arquivos das
              pastas autorizadas.
            </p></template
          >
          <div>
            <button class="primary" :disabled="busy">Salvar parâmetros</button>
          </div>
        </form></BaseSectionCard
      >
      <BaseSectionCard v-if="sources" title="Aplicações autorizadas"
        ><form class="sync-form" @submit.prevent="issue('create')">
          <label
            >Aplicação de origem<input
              v-model.trim="name"
              required
              maxlength="80"
              placeholder="Ex. ERP da loja" /></label
          ><label
            >Canal<select v-model="channel">
              <option value="api">API local</option>
              <option value="webhook">Webhook</option>
              <option value="websocket">WebSocket fiscal</option>
            </select></label
          >
          <div>
            <button class="primary" :disabled="busy">Gerar token local</button>
          </div>
        </form>
        <label v-if="secret" class="sync-feedback"
          >Copie o token desta origem<input
            readonly
            :value="secret"
            @focus="($event.target as HTMLInputElement).select()"
          /><button class="secondary" @click="secret = ''">
            Ocultar
          </button></label
        >
        <table class="sync-table">
          <thead>
            <tr>
              <th>Aplicação</th>
              <th>Canal</th>
              <th>Autorização</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="s in config.sources" :key="s.id">
              <td>{{ s.name }}</td>
              <td>{{ s.channel }}</td>
              <td>
                <template v-if="s.active"
                  ><button class="secondary" @click="confirm = 'rotate' + s.id">
                    Renovar
                  </button>
                  <button class="secondary" @click="confirm = 'revoke' + s.id">
                    Revogar
                  </button>
                  <span v-if="confirm.endsWith(String(s.id))">
                    <button
                      class="primary"
                      :disabled="busy"
                      @click="
                        issue(
                          confirm.startsWith('rotate') ? 'rotate' : 'revoke',
                          s.id,
                        )
                      "
                    >
                      Confirmar
                    </button>
                    <button class="secondary" @click="confirm = ''">
                      Cancelar
                    </button></span
                  ></template
                ><span v-else>Revogada</span>
              </td>
            </tr>
          </tbody>
        </table>
        <h3>Endereços para o ERP</h3>
        <p>O WebSocket fiscal usa a porta da API local e o token da origem WebSocket.
          Envie uma mensagem JSON com <code>filename</code> e <code>content_base64</code>.</p>
        <p>
          <code>POST {{ base }}/v1/arquivos</code> ·
          <code>POST {{ base }}/webhooks/arquivos</code> ·
          <code>WS ws://127.0.0.1:{{ config.port }}/v1/arquivos/ws</code>
        </p>
        <p>
          Envie o arquivo no corpo, com os cabeçalhos
          <code>Authorization: Bearer TOKEN_LOCAL</code> e
          <code>X-File-Name</code>. A resposta contém o protocolo local. O
          relatório registra o recibo do Escritura quando o servidor confirma a
          entrega.
        </p></BaseSectionCard
      >
    </template></BasePage
  >
</template>
