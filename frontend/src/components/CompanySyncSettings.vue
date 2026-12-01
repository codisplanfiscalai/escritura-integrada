<script setup>
import { computed, ref, watch } from 'vue'
import { api } from '../lib/workspace'

const props = defineProps({ companyId: { type: Number, required: true } })
const data = ref({ installations: [], units: [] }),
  name = ref(''),
  unit = ref(null),
  analytics = ref(false)
const secret = ref(''),
  message = ref(''),
  busy = ref(false),
  confirmId = ref(''),
  confirmAction = ref('')
const endpoint = computed(() => location.origin + '/integrations/v1/sync')
let revision = 0
async function load() {
  const n = ++revision,
    cid = props.companyId
  data.value = { installations: [], units: [] }
  try {
    const result = await api('/companies/' + cid + '/integrations/sync')
    if (n === revision) data.value = result
  } catch (e) {
    if (n === revision) message.value = e.message
  }
}
watch(
  () => props.companyId,
  () => {
    secret.value = ''
    name.value = ''
    message.value = ''
    confirmId.value = ''
    load()
  },
  { immediate: true },
)
async function save(id, action, body) {
  if (busy.value) return
  const cid = props.companyId
  busy.value = true
  message.value = ''
  secret.value = ''
  try {
    const url =
      '/companies/' +
      cid +
      '/integrations/sync' +
      (id ? '/' + id + '/' + action : '')
    const result = await api(url, { method: 'POST', body })
    if (cid !== props.companyId) return
    secret.value = result.token || ''
    confirmId.value = ''
    name.value = ''
    await load()
  } catch (e) {
    if (cid === props.companyId) message.value = e.message
  } finally {
    busy.value = false
  }
}
function confirm(row, action) {
  secret.value = ''
  confirmId.value = row.id
  confirmAction.value = action
}
</script>
<template>
  <section aria-label="Sincronizador da empresa">
    <h3>Escritura Sync</h3>
    <p>Use esta URL e o token da instalação no computador do cliente.</p>
    <label
      >URL da API do Escritura<input
        readonly
        :value="endpoint"
        @focus="$event.target.select()"
    /></label>
    <p v-if="message" class="message error" role="alert">{{ message }}</p>
    <form
      class="form-grid"
      @submit.prevent="save(null, '', { name, unit, analytics })"
    >
      <label
        >Nome da instalação<input
          v-model.trim="name"
          required
          maxlength="100"
          placeholder="Ex. ERP da matriz"
      /></label>
      <label
        >Estabelecimento<select v-model="unit">
          <option :value="null">Matriz desta empresa</option>
          <option v-for="u in data.units" :key="u.id" :value="u.id">
            {{ u.name }} · {{ u.tax_id }}
          </option>
        </select></label
      >
      <label class="inline-choice"
        ><input type="checkbox" v-model="analytics" />Liberar apuração
        documental e visualização de XML no cliente</label
      >
      <button class="primary" :disabled="busy">Emitir token</button>
    </form>
    <div v-if="secret" class="message success">
      <label
        >Token de autenticação · copie agora<input
          readonly
          :value="secret"
          @focus="$event.target.select()" /></label
      ><button type="button" @click="secret = ''">Ocultar token</button>
    </div>
    <table>
      <thead>
        <tr>
          <th>Instalação</th>
          <th>CNPJ</th>
          <th>Último contato</th>
          <th>Fila local</th>
          <th>Validade</th>
          <th>Apuração local</th>
          <th>Ações</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in data.installations" :key="row.id">
          <td>{{ row.name }}</td>
          <td>{{ row.tax_id }}</td>
          <td>
            {{
              row.last_seen
                ? new Date(row.last_seen * 1000).toLocaleString('pt-BR')
                : 'Aguardando conexão'
            }}
          </td>
          <td>
            <template v-if="row.queue_status">
              {{ row.queue_status.paused ? 'Pausado' : 'Em execução' }} · {{ row.queue_status.pending }} pendente(s),
              {{ row.queue_status.errors }} com erro
              <small class="cell-secondary">{{ new Date(row.queue_reported_at).toLocaleString('pt-BR') }}</small>
            </template>
            <span v-else>Sem informação da fila</span>
          </td>
          <td>
            {{
              row.revoked
                ? 'Revogado'
                : new Date(row.expires * 1000).toLocaleDateString('pt-BR')
            }}
          </td>
          <td>
            <input
              type="checkbox"
              aria-label="Permitir apuração documental local"
              :checked="!!row.analytics"
              :disabled="busy || !!row.revoked"
              @change="
                save(row.id, 'features', { analytics: $event.target.checked })
              "
            />
          </td>
          <td v-if="confirmId === row.id">
            <span>{{
              confirmAction === 'rotate'
                ? 'Substituir o token atual?'
                : 'Revogar o acesso desta instalação?'
            }}</span>
            <button :disabled="busy" @click="save(row.id, confirmAction, {})">
              Confirmar
            </button>
            <button @click="confirmId = ''">Cancelar</button>
          </td>
          <td v-else>
            <button
              :disabled="busy || !!row.revoked"
              @click="confirm(row, 'rotate')"
            >
              Renovar token
            </button>
            <button
              :disabled="busy || !!row.revoked"
              @click="confirm(row, 'revoke')"
            >
              Revogar
            </button>
          </td>
        </tr>
        <tr v-if="!data.installations.length">
          <td colspan="7">Nenhuma instalação cadastrada.</td>
        </tr>
      </tbody>
    </table>
  </section>
</template>
