<script setup lang="ts">
import { computed, ref } from 'vue'
import AppPageTitleBar from '../components/base/AppPageTitleBar.vue'
import DashboardMetricCard from '../components/dashboard/DashboardMetricCard.vue'
import DashboardQuickActions from '../components/dashboard/DashboardQuickActions.vue'
import DashboardHealthPanel from '../components/dashboard/DashboardHealthPanel.vue'
import DashboardChartCard from '../components/dashboard/DashboardChartCard.vue'
import BaseSectionCard from '../components/base/BaseSectionCard.vue'
import {
  snapshot,
  command,
  date,
  stateLabel,
  networkLabel,
} from '../services/agent'
const s = snapshot
const metrics = computed(() => [
  { filter: 'pending', title: 'Na fila', value: s.value?.counts.pending, icon: 'sync', status: 'info' },
  { filter: 'error', title: 'Reenvio ou correção', value: s.value?.counts.error, icon: 'alert', status: 'warning' },
  { filter: 'delivered', title: 'Recebidos pelo Escritura', value: s.value?.counts.delivered, icon: 'file', status: 'success' },
  { filter: 'review', title: 'Em revisão no Escritura', value: s.value?.reviews, icon: 'clipboard', status: 'neutral' },
] as const)
const message = ref('')
const busy = ref(false)
async function action(name: string) {
  busy.value = true
  try {
    await command(name)
    message.value =
      name === 'scan'
        ? 'Varredura solicitada ao monitor.'
        : name === 'pause'
          ? 'Pausa solicitada. Um envio já iniciado pode concluir.'
          : 'Monitor retomado.'
  } catch (e) {
    message.value = String(e)
  } finally {
    busy.value = false
  }
}
const health = computed(() => [
  { label: 'Conexão com o Escritura', value: networkLabel(s.value?.net || '') },
  { label: 'Última varredura', value: date(s.value?.scanned) },
  { label: 'Último recibo', value: date(s.value?.counts.last_delivery) },
  {
    label: 'Pastas monitoradas',
    value: String(s.value?.folders.length ?? '—'),
  },
])
const days = computed(() =>
  Array.from({ length: 7 }, (_, i) => {
    const d = new Date()
    d.setDate(d.getDate() - 6 + i)
    const day = [
      d.getFullYear(),
      String(d.getMonth() + 1).padStart(2, '0'),
      String(d.getDate()).padStart(2, '0'),
    ].join('-')
    return {
      label: d.toLocaleDateString('pt-BR', {
        day: '2-digit',
        month: '2-digit',
      }),
      count: s.value?.daily.find((v) => v.day === day)?.count || 0,
    }
  }),
)
const max = computed(() => Math.max(1, ...days.value.map((d) => d.count)))
</script>
<template>
  <div class="page-content-scroll dashboard-page">
    <AppPageTitleBar
      title="Visão geral"
      eyebrow="Central de sincronização"
      subtitle="Documentos fiscais desta instalação"
      icon="chart"
      ><template #actions>
        <template v-if="s?.config"
          ><button
            class="secondary"
            :disabled="busy"
            @click="action(s.paused ? 'resume' : 'pause')"
          >
            {{ s.paused ? 'Retomar' : 'Pausar' }}</button
          ><button
            class="primary"
            :disabled="busy || s.paused"
            @click="action('scan')"
          >
            Sincronizar agora
          </button></template
        >
        <RouterLink v-else class="sync-primary-link" to="/pareamento"
          >Parear instalação</RouterLink
        >
      </template></AppPageTitleBar
    >
    <p v-if="message" class="sync-feedback" role="status">{{ message }}</p>
    <section class="dashboard-metrics-grid">
      <RouterLink v-for="metric in metrics" :key="metric.filter" class="sync-metric-link"
          :to="{ path: '/fila', query: { situacao: metric.filter } }"
          :aria-label="metric.title + ' · abrir fila filtrada'">
        <DashboardMetricCard :title="metric.title" :value="metric.value ?? '—'" :icon="metric.icon" :status="metric.status"/>
      </RouterLink>
    </section>
    <div v-if="s && !s.config" class="sync-notice">
      <strong>Instalação aguardando pareamento</strong
      ><span>
        Tenha em mãos a URL do Escritura, o código da empresa e a credencial
        emitida pelo escritório.</span
      >
    </div>
    <section class="sync-dashboard-grid">
      <DashboardHealthPanel :items="health" /><DashboardChartCard
        title="Entregas por dia"
        subtitle="Recibos confirmados nos últimos sete dias"
        ><div class="sync-chart" aria-label="Documentos entregues por dia">
          <div v-for="d in days" :key="d.label">
            <strong>{{ d.count }}</strong>
            <div class="sync-bar-track">
              <span :style="{ height: (d.count / max) * 100 + '%' }" />
            </div>
            <small>{{ d.label }}</small>
          </div>
        </div></DashboardChartCard
      >
    </section>
    <section class="sync-dashboard-grid">
      <BaseSectionCard title="Arquivos recentes"
        ><template #actions
          ><RouterLink to="/fila">Ver fila</RouterLink></template
        >
        <div v-if="s?.files.length" class="recent-list">
          <div v-for="f in s.files.slice(0, 5)" :key="f.id" class="recent-row">
            <strong>{{ f.name }}</strong
            ><span>{{ stateLabel(f) }}</span>
          </div>
        </div>
        <p v-else class="muted-text">
          Os arquivos aparecem aqui após a primeira varredura.
        </p></BaseSectionCard
      >
      <DashboardQuickActions
        :actions="[
          { title: 'Pastas monitoradas', route: '/pastas', icon: 'docs' },
          { title: 'Diagnóstico', route: '/diagnostico', icon: 'activity' },
          { title: 'Atualizações', route: '/atualizacoes', icon: 'shield' },
        ]"
      />
    </section>
  </div>
</template>
