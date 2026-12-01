<script setup lang="ts">
import { computed, onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import BasePage from "../../components/base/BasePage.vue";
import MonitorPage from "../../modules/sincronizador/pages/MonitorPage.vue";
import QueuePage from "../../modules/sincronizador/pages/QueuePage.vue";
import ReportsPage from "../../modules/sincronizador/pages/ReportsPage.vue";
import FileInspection from "../../modules/sincronizador/components/FileInspection.vue";
import FiscalOverview from "../../modules/sincronizador/components/FiscalOverview.vue";
import { date, failure, refresh, snapshot, workerLabel } from "../../modules/sincronizador/agent";
import { desktopAgent, syncLocation } from "../../modules/sincronizador/navigation";
const props = defineProps<{initialTab?: string; title?: string}>();
const route = useRoute(), router = useRouter();
const tabs = computed(() => [
  { key: "visao", label: "Visão fiscal" },
  { key: "monitor", label: "Monitor Fiscal" },
  { key: "arquivos", label: "Arquivos e histórico" },
  { key: "previa", label: "Prévia de arquivos" },
  { key: "relatorios", label: "Relatórios" },
  ...(snapshot.value?.local_analytics ? [{ key: "apuracao", label: "Apuração documental" }] : []),
]);
const current = computed(() => tabs.value.find(item => item.key === route.query.aba)?.key || props.initialTab || "visao");
onMounted(() => { if (desktopAgent()) void refresh(); });
</script>

<template>
  <BasePage :title="title || 'Sincronização'" icon="sync">
    <template v-if="desktopAgent()">
      <div v-if="snapshot" class="dashboard-metrics-grid">
        <div class="kpi"><strong>Pendências</strong><span>{{ snapshot.counts.pending }}</span></div>
        <div class="kpi"><strong>Erros</strong><span>{{ snapshot.counts.error }}</span></div>
        <div class="kpi"><strong>Última entrega</strong><span>{{ date(snapshot.counts.last_delivery) }}</span></div>
        <div class="kpi"><strong>Monitor</strong><span>{{ workerLabel }}</span></div>
      </div>
      <p v-if="failure" role="alert" class="alert error">{{ failure }}</p>
      <nav v-if="!initialTab" class="sync-tabs" aria-label="Consultas de sincronização">
        <button v-for="tab in tabs" :key="tab.key" type="button" class="secondary"
          :aria-current="tab.key === current ? 'page' : undefined" @click="router.replace(syncLocation(tab.key))">{{ tab.label }}</button>
      </nav>
      <FiscalOverview v-if="current === 'visao'" />
      <MonitorPage v-else-if="current === 'monitor'" />
      <QueuePage v-else-if="current === 'arquivos'" />
      <FileInspection v-else-if="current === 'previa'" />
      <ReportsPage v-else :analysis="current === 'apuracao'" />
    </template>
    <p v-else>Abra a instalação desktop para conferir os arquivos sincronizados neste computador.</p>
  </BasePage>
</template>
