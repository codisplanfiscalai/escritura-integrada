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
  error = ref('')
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
        r.files.find((e) => e.id === selected.value?.id) ?? selected.value
    error.value = ''
  } catch (e) {
    if (rev === generation) error.value = String(e)
  }
}
function schedule() {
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
watch(snapshot, schedule, { immediate: true })
onActivated(() => {
  active = true
  schedule()
})
onDeactivated(() => {
  active = false
  selected.value = null
  window.clearTimeout(delay)
})
onBeforeUnmount(() => window.clearTimeout(delay))
async function act() {
  if (!selected.value) return
  try {
    await command(
      selected.value.receipt ? 'receipt' : 'retry',
      selected.value.id,
    )
    await load()
  } catch (e) {
    error.value = String(e)
  }
}
</script>
<template>
  <section class="sync-module" aria-label="Arquivos e histórico"
    ><div class="card sync-controls">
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
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <BaseDataGrid
      :rows="rows"
      :columns="columns"
      empty-text="Nenhum arquivo corresponde ao filtro."
      ><template #actions="{ row }"
        ><button
          class="secondary"
          @click="selected = items.find((f) => f.id === row.id) ?? null"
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
          <dd v-else>Origem legada</dd>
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
        <button v-if="user?.admin" class="primary" @click="act">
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
