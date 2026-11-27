<script setup lang="ts">
import {
  ref,
  computed,
  watch,
  onActivated,
  onDeactivated,
  onBeforeUnmount,
} from 'vue'
import { useRoute } from 'vue-router'
import BaseDataGrid from '../../../components/base/BaseDataGrid.vue'
import FileInspection from '../components/FileInspection.vue'
import AppModal from '../../../components/AppModal.vue'
import {
  snapshot,
  user,
  invoke,
  command,
  date,
  formatCompetence,
  pathLabel,
  stateLabel,
  type Entry,
} from '../agent'
const filter = ref('all'),
  period = ref(''),
  term = ref(''),
  page = ref(0),
  total = ref(0),
  items = ref<Entry[]>([]),
  selected = ref<Entry | null>(null),
  error = ref(''), acting = ref(false), feedback = ref(''), loading = ref(false)
const shortcuts = [
  { id: 'all', label: 'Todos', key: 'total' },
  { id: 'pending', label: 'Na fila', key: 'pending' },
  { id: 'error', label: 'Reenvio ou correção', key: 'error' },
  { id: 'delivered', label: 'Recebidos pelo Escritura', key: 'delivered' },
] as const
let generation = 0,
  delay: number | undefined,
  active = true
const columns = [
  { key: 'name', label: 'Arquivo' },
  { key: 'kind', label: 'Conteúdo' },
  { key: 'origin', label: 'Origens' },
  { key: 'competence', label: 'Competência' },
  { key: 'state', label: 'Situação' },
  { key: 'when', label: 'Última entrega' },
]
const rows = computed(() =>
  items.value.map((f) => ({
    id: f.id,
    name: f.name,
    kind: f.kind || 'Sem identificação',
    origin: origins(f).map(pathLabel).join(' · '),
    competence: formatCompetence(f.competence),
    state: stateLabel(f),
    when: date(f.delivered),
  })),
)
async function load() {
  if (!active) return
  const rev = ++generation
  loading.value = true
  try {
    const r = await invoke<{ files: Entry[]; total: number; page: number }>(
      'list_files',
      { filter: filter.value, term: term.value, page: page.value, period: period.value },
    )
    if (rev !== generation) return
    items.value = r.files
    total.value = r.total
    page.value = r.page
    if (selected.value)
      selected.value =
        r.files.find((e) => e.id === selected.value?.id) ?? null
    error.value = ''
  } catch (e) {
    if (rev === generation) error.value = String(e)
  } finally {
    if (rev === generation) loading.value = false
  }
}
function schedule() {
  if (!active) return
  generation++
  window.clearTimeout(delay)
  delay = window.setTimeout(load, 180)
}
function origins(entry: Entry) {
  return entry.origins?.length ? entry.origins : entry.path ? [entry.path] : [];
}
const route = useRoute()
watch(
  () => [route.path, route.query.situacao, route.query.competencia],
  () => {
    if (!['/sincronizacao','/documentos'].includes(route.path)) return
    const value = route.query.situacao
    filter.value =
      typeof value === 'string' &&
      ['pending', 'error', 'delivered', 'review', 'valid', 'invalid', 'partial', 'awaiting'].includes(value)
        ? value
        : 'all'
    const competence = route.query.competencia
    period.value = typeof competence === 'string' && /^\d{4}-(0[1-9]|1[0-2])$/.test(competence) ? competence : ''
  },
  { immediate: true },
)
watch([filter, term, period], () => {
  page.value = 0
  schedule()
})
watch(page, schedule)
const binding = computed(() => [user.value?.login, snapshot.value?.config?.company, snapshot.value?.config?.est].join('/'))
watch(binding, () => {
  items.value = []; selected.value = null; total.value = 0; page.value = 0
  feedback.value = ''; error.value = ''; schedule()
}, {flush:'sync'})
watch(snapshot, schedule, { immediate: true })
onActivated(() => {
  active = true
  schedule()
})
onDeactivated(() => {
  active = false
  generation++
  selected.value = null
  window.clearTimeout(delay)
})
onBeforeUnmount(() => { active=false; generation++; window.clearTimeout(delay) })
async function act() {
  const entry = selected.value, scope = binding.value
  if (!entry || acting.value || !user.value?.admin) return
  acting.value = true
  feedback.value = ''; error.value = ''
  try {
    await command(entry.receipt ? 'receipt' : 'retry', entry.id)
    if (active && scope === binding.value) {
      feedback.value = entry.receipt ? 'Consulta do protocolo agendada.' : 'Nova tentativa agendada para o monitor.'
      await load()
    }
  } catch (e) {
    if (active && scope === binding.value) error.value = String(e)
  } finally { acting.value = false }
}
</script>
<template>
  <section class="sync-module" aria-label="Arquivos e histórico">
    <div v-if="snapshot?.counts" class="card queue-summary">
      <h2>Fila do estabelecimento</h2>
      <div class="queue-shortcuts" aria-label="Filtrar por situação">
        <button v-for="item in shortcuts" :key="item.id" type="button" class="secondary"
          :aria-pressed="filter===item.id" @click="filter=item.id">
          <span>{{ item.label }}</span><strong>{{ snapshot.counts[item.key] }}</strong>
        </button>
      </div>
    </div>
    <div class="card sync-controls">
      <label
        >Pesquisar<input
          v-model="term"
          maxlength="160"
          placeholder="Nome, chave, hash ou protocolo" /></label
      ><label
        >Situação<select v-model="filter">
          <option value="all">Todas</option>
          <option value="pending">Na fila</option>
          <option value="error">Reenvio ou correção</option>
          <option value="delivered">Recebido pelo Escritura</option>
          <option value="review">Revisão no Escritura</option>
          <option value="valid">Validados pelo Escritura</option>
          <option value="invalid">Rejeitados ou em revisão</option>
          <option value="partial">Validação parcial</option>
          <option value="awaiting">Aguardando validação</option>
        </select></label
      >
      <label>Competência fiscal<input v-model="period" type="month" /></label>
      <button v-if="filter!=='all' || term || period" class="secondary" type="button"
        @click="filter='all'; term=''; period=''">Limpar filtros</button>
    </div>
    <p v-if="error && !selected" role="alert" class="alert error">{{ error }}</p>
    <p v-if="feedback && !selected" role="status">{{ feedback }}</p>
    <BaseDataGrid
       :aria-busy="loading" :rows="rows"
      :columns="columns"
      empty-text="Nenhum arquivo corresponde ao filtro."
      ><template #actions="{ row }"
        ><button
          class="secondary"
          @click="feedback=''; selected = items.find((f) => f.id === row.id) ?? null"
        >
          Detalhes
        </button></template
      ></BaseDataGrid
    >
    <div class="sync-pagination">
      <span
        >{{ total }} arquivo(s) · página {{ page + 1 }} de
        {{ Math.max(1, Math.ceil(total / 50)) }}</span
      ><button class="secondary" :disabled="page === 0" @click="page--">
        Anterior</button
      ><button
        class="secondary"
        :disabled="(page + 1) * 50 >= total"
        @click="page++"
      >
        Próxima
      </button>
    </div>
    <AppModal
      :open="!!selected"
      :title="selected?.name || 'Arquivo'"
      width="xl"
      @close="selected = null"
      ><template v-if="selected"
        ><dl class="sync-kv">
          <dt>Situação</dt>
          <dd>{{ stateLabel(selected) }}</dd>
          <dt>Competência fiscal</dt>
          <dd>{{ formatCompetence(selected.competence) }}</dd>
          <dt>Origens</dt>
          <dd v-if="origins(selected).length">
            <ul><li v-for="source in origins(selected)" :key="source">{{ pathLabel(source) }}</li></ul>
          </dd>
          <dd v-else>Origem não registrada</dd>
          <dt>Identificação local</dt>
          <dd>
            {{ selected.kind || '—' }} ·
            {{ selected.doc || 'Chave não identificada' }}
          </dd>
          <dt>SHA-256</dt>
          <dd>{{ selected.id }}</dd>
          <dt>Protocolo</dt>
          <dd>{{ selected.receipt || 'Aguardando recibo' }}</dd>
          <dt>Próxima tentativa</dt>
          <dd>
            {{
              selected.receipt || selected.hold
                ? '—'
                : date(Math.max(selected.next, snapshot?.net_until || 0))
            }}
          </dd>
          <dt>Tentativas com falha</dt>
          <dd>{{ selected.tries }}</dd>
          <dt v-if="selected.detail || selected.error">Motivo</dt>
          <dd v-if="selected.detail || selected.error">
            {{ selected.detail || selected.error }}
          </dd>
        </dl>
        <FileInspection v-if="selected" :sha="selected.id" />
        <p v-if="error" role="alert" class="alert error">{{ error }}</p>
        <p v-if="feedback" role="status">{{ feedback }}</p>
        <button v-if="user?.admin" class="primary" :disabled="acting" @click="act">
          {{
            selected.receipt
              ? 'Atualizar situação pelo protocolo'
              : 'Agendar nova tentativa'
          }}
        </button></template
      ></AppModal
    ></section
  >
</template>

<style scoped>
.queue-summary { display:grid;gap:12px;padding:16px; }
.queue-summary h2 { font-size:1rem;margin:0; }
.queue-shortcuts { display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:8px; }
.queue-shortcuts button { display:flex;align-items:center;justify-content:space-between;gap:8px;text-align:left; }
.queue-shortcuts button[aria-pressed="true"] { border-color:var(--primary);box-shadow:inset 0 -2px var(--primary); }
.queue-shortcuts strong { font-variant-numeric:tabular-nums; }
</style>
