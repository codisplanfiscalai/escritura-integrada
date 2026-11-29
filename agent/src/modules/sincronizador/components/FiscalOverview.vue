<script setup lang="ts">
import { onActivated, onDeactivated, onMounted, ref, watch } from 'vue'
import DashboardMetricCard from '../../../components/dashboard/DashboardMetricCard.vue'
import BaseSectionCard from '../../../components/base/BaseSectionCard.vue'
import BaseDataGrid from '../../../components/base/BaseDataGrid.vue'
import AppModal from '../../../components/AppModal.vue'
import FileInspection from './FileInspection.vue'
import { date, formatCompetence, invoke, snapshot, stateLabel, type Entry } from '../agent'
import { syncLocation } from '../navigation'

const period = ref('')
const result = ref<{ counts: Record<string, number>; recent: Entry[] } | null>(null)
const inspection = ref<Entry | null>(null)
const busy = ref(false)
const error = ref('')
let generation = 0
let active = true
const indicators = [
  { key: 'valid', filter: 'valid', title: 'Validados', subtitle: 'Confirmados pelo Escritura', icon: 'shield', status: 'success' },
  { key: 'review', filter: 'invalid', title: 'Em revisão', subtitle: 'Rejeitados ou aguardando correção', icon: 'alert', status: 'error' },
  { key: 'partial', filter: 'partial', title: 'Validação parcial', subtitle: 'Lotes com parte dos arquivos aceitos', icon: 'docs', status: 'warning' },
  { key: 'pending', filter: 'awaiting', title: 'Aguardando validação', subtitle: 'Na fila, em análise ou em nova tentativa', icon: 'activity', status: 'neutral' },
] as const
const columns = [
  { key: 'name', label: 'Arquivo' },
  { key: 'kind', label: 'Tipo' },
  { key: 'period', label: 'Competência' },
  { key: 'state', label: 'Situação' },
]
async function load() {
  if (!active || !snapshot.value?.config) return
  const current = ++generation
  busy.value = true
  error.value = ''
  try {
    const data = await invoke<NonNullable<typeof result.value>>('fiscal_overview', { period: period.value })
    if (current === generation) result.value = data
  } catch (err) {
    if (current === generation) {
      result.value = null
      error.value = String(err)
    }
  } finally {
    if (current === generation) busy.value = false
  }
}
watch(period, () => { result.value = null; void load() })
watch([() => snapshot.value?.config?.company, () => snapshot.value?.config?.est], () => {
  generation++; inspection.value = null; result.value = null; busy.value = false; error.value = ''
  void load()
}, {flush:'sync'})
watch([() => snapshot.value?.counts?.total, () => snapshot.value?.counts?.delivered,
  () => snapshot.value?.reviews, () => snapshot.value?.counts?.error,
  () => snapshot.value?.files?.map(file => file.processing).join('|')], () => { void load() })
onMounted(() => { if (!busy.value) void load() })
onActivated(() => { active = true; if (!busy.value) void load() })
onDeactivated(() => { active = false; generation++; inspection.value = null; busy.value = false })
</script>

<template>
  <BaseSectionCard title="Documentos fiscais" class="sync-fiscal-overview">
    <div class="sync-fiscal-heading">
      <label>Competência fiscal
        <input v-model="period" type="month" aria-label="Competência fiscal" />
      </label>
      <button v-if="period" class="secondary" type="button" @click="period = ''">Todas as competências</button>
      <button class="secondary" type="button" :disabled="busy" @click="load">Atualizar documentos</button>
      <RouterLink class="link-button secondary" :to="syncLocation('previa')">Abrir XML local</RouterLink>
      <RouterLink class="link-button secondary" :to="syncLocation('arquivos', { competencia: period || undefined })">Ver todos os arquivos</RouterLink>
    </div>
    <p v-if="busy" role="status">Consultando documentos…</p>
    <p v-if="error" role="alert" class="alert error">{{ error }}</p>
    <template v-if="result">
      <div class="sync-fiscal-metrics">
        <RouterLink v-for="item in indicators" :key="item.key" :aria-label="item.title + ' · ' + (result.counts[item.key] || 0)"
          :to="syncLocation('arquivos', { situacao: item.filter, competencia: period || undefined })">
          <DashboardMetricCard :title="item.title" :subtitle="item.subtitle" :icon="item.icon"
            :status="item.status" :value="result.counts[item.key] || 0" />
        </RouterLink>
      </div>
      <h3>Arquivos recentes</h3>
      <BaseDataGrid :columns="columns" empty-text="Nenhum arquivo encontrado para esta competência."
        :rows="result.recent.map(file => ({ id: file.id, name: file.name, kind: file.kind || 'A identificar',
          period: formatCompetence(file.competence), state: stateLabel(file) }))">
        <template #actions="{ row }">
          <button class="secondary" type="button" @click="inspection = result?.recent.find(file => file.id === row.id) || null">
            Conferir
          </button>
        </template>
      </BaseDataGrid>
    </template>
    <p v-else-if="!busy && !error && !snapshot?.config">Vincule o sincronizador a uma empresa para acompanhar os arquivos.</p>
    <AppModal :open="!!inspection" :title="inspection?.name || 'Documento fiscal'"
      :subtitle="inspection ? stateLabel(inspection) + ' · ' + formatCompetence(inspection.competence) : undefined"
      width="xl" @close="inspection = null">
      <template v-if="inspection">
        <p v-if="inspection.detail || inspection.error" class="alert">{{ inspection.detail || inspection.error }}</p>
        <p v-if="inspection.receipt">Protocolo {{ inspection.receipt }} · {{ date(inspection.delivered) }}</p>
        <FileInspection :sha="inspection.id" />
      </template>
    </AppModal>
  </BaseSectionCard>
</template>

<style scoped>
.sync-fiscal-heading{display:flex;gap:.6rem;flex-wrap:wrap;align-items:flex-end;margin-bottom:1rem}
.sync-fiscal-heading label{display:grid;gap:.35rem;font-weight:600}
.sync-fiscal-heading > a,.sync-fiscal-metrics > a{text-decoration:none;color:inherit}
.sync-fiscal-heading > a:focus-visible,.sync-fiscal-metrics > a:focus-visible{outline:2px solid currentColor;outline-offset:3px}
.sync-fiscal-metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(208px,1fr));gap:.75rem;margin-bottom:1rem}
.sync-fiscal-metrics :deep(.dashboard-metric){height:100%;padding:1rem;box-sizing:border-box}
.sync-fiscal-overview h3{margin:1rem 0 .5rem}
</style>
