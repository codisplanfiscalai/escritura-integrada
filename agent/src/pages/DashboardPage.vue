<script setup lang="ts">
import {
  snapshot,
  refresh,
  workerLabel,
  cnpj,
  networkLabel,
  date,
} from "../modules/sincronizador/agent";
import { useSessionStore } from "../stores/session";
import { visibleMenuItems } from "../config/navigation";
import { storageKey } from "../config/appBranding";
import { computed, onMounted, ref, watch } from "vue";
import { getBootstrap } from "../services/crud";
import {
  appFeatures,
  dashboardConfig,
  projectConfig,
} from "../config/projectConfig";
import DashboardMetricCard from "../components/dashboard/DashboardMetricCard.vue";
import DashboardStatusCard from "../components/dashboard/DashboardStatusCard.vue";
import DashboardQuickActions from "../components/dashboard/DashboardQuickActions.vue";
import DashboardHealthPanel from "../components/dashboard/DashboardHealthPanel.vue";
import DashboardRecentEvents from "../components/dashboard/DashboardRecentEvents.vue";
import DashboardChartCard from "../components/dashboard/DashboardChartCard.vue";
import DashboardModuleStatus from "../components/dashboard/DashboardModuleStatus.vue";
import AppPageTitleBar from "../components/base/AppPageTitleBar.vue";
import FiscalOverview from "../modules/sincronizador/components/FiscalOverview.vue";
import { desktopAgent } from "../modules/sincronizador/navigation";

const loading = ref(false);
const stats = ref<Record<string, unknown>>({});
const error = ref("");
const dashboardCustomizerOpen = ref(false);
const dashboardWidgets = ref({
  metrics: true,
  health: true,
  quickActions: true,
  modules: true,
  recentEvents: true,
  charts: true,
  fiscal: true,
});

const session = useSessionStore();
const userKey = () =>
  storageKey(`dashboard-widgets:${session.user?.id || "local"}`);
try {
  const remembered = JSON.parse(localStorage.getItem(userKey()) || "{}");
  for (const k of Object.keys(
    dashboardWidgets.value,
  ) as (keyof typeof dashboardWidgets.value)[]) {
    if (typeof remembered[k] === "boolean")
      dashboardWidgets.value[k] = remembered[k];
  }
} catch {
  /* Preferências locais antigas podem ser descartadas. */
}
watch(
  dashboardWidgets,
  (value) => localStorage.setItem(userKey(), JSON.stringify(value)),
  { deep: true },
);
const days = computed(() => snapshot.value?.daily || []);
const maxDay = computed(() => Math.max(1, ...days.value.map((d) => d.count)));
const queueParts = computed(() => {
  const c = snapshot.value?.counts;
  if (!c) return [];
  return [
    { name: "Recebidos", count: c.delivered, tone: "info" },
    {
      name: "Pendentes",
      count: Math.max(0, c.total - c.delivered - c.error),
      tone: "warning",
    },
    { name: "Com erro", count: c.error, tone: "error" },
  ];
});
function resetDashboardWidgets() {
  dashboardWidgets.value = {
    metrics: true,
    health: true,
    quickActions: true,
    modules: true,
    recentEvents: true,
    charts: true,
    fiscal: true,
  };
}

async function load() {
  loading.value = true;
  error.value = "";
  try {
    stats.value = await getBootstrap();
    if (session.can("sync:view")) await refresh();
  } catch (err) {
    error.value =
      err instanceof Error ? err.message : "Falha ao carregar dashboard.";
  } finally {
    loading.value = false;
  }
}

const modules = computed(() => [
  { label: "Licenciamento", enabled: appFeatures.licensing },
  { label: "API interna", enabled: appFeatures.internalApi },
  { label: "Integrações", enabled: appFeatures.integrations },
  { label: "Sincronização", enabled: appFeatures.sync },
  { label: "Serviço Windows", enabled: appFeatures.windowsService },
  { label: "Serviço Linux", enabled: appFeatures.linuxService },
  { label: "Tray", enabled: appFeatures.tray },
]);

const quickActions = computed(() => {
  const icons: Record<string, string> = {
    "/sincronizacao": "sync", "/documentos": "file", "/configuracoes": "settings", "/servico-windows": "activity", "/empresas": "building", "/usuarios": "users",
    "/perfis": "shield", "/runtime": "activity", "/documentacao/scalar": "docs",
  };
  return visibleMenuItems()
    .filter(item => icons[item.route] && (!item.permission || session.can(item.permission)))
    .map(item => ({ title: item.title, route: item.route, icon: icons[item.route] }));
});

const recentEvents = computed(() =>
  (snapshot.value?.files ?? []).slice(0, 5).map((f) => ({
    title: f.name,
    subtitle: f.receipt
      ? `Recibo ${f.receipt} · ${date(f.delivered)}`
      : f.error || "Aguardando envio",
    tone: f.error ? "warning" : "info",
  })),
);

onMounted(load);
</script>

<template>
  <div class="page-content-scroll dashboard-page">
    <AppPageTitleBar
      title="Dashboard"
      subtitle="Sistema, serviços locais e sincronização com o Escritura."
      eyebrow="Escritura Sync"
      icon="chart"
    >
      <template #actions>
        <button
          class="secondary"
          type="button"
          @click="dashboardCustomizerOpen = !dashboardCustomizerOpen"
        >
          Personalizar dashboard
        </button>
        <button class="primary" :disabled="loading" @click="load">
          {{ loading ? "Atualizando..." : "Atualizar" }}
        </button>
      </template>
    </AppPageTitleBar>

    <p v-if="snapshot && !snapshot.config && session.can('config:manage') && session.can('empresas:view')" class="sync-notice">
      Vincule esta instalação no cadastro da empresa. <RouterLink to="/empresas?configurar=conexao">Configurar empresa</RouterLink>
    </p>

    <section v-if="dashboardCustomizerOpen" class="dashboard-customizer-panel">
      <div>
        <p class="eyebrow">Personalização da dashboard</p>
        <h3>Widgets visíveis</h3>
        <p>
          Preferência visual local para organizar a tela inicial sem alterar
          regras de negócio.
        </p>
      </div>
      <div class="dashboard-customizer-options">
        <label
          ><input v-model="dashboardWidgets.metrics" type="checkbox" />
          Indicadores</label
        >
        <label
          ><input v-model="dashboardWidgets.health" type="checkbox" /> Saúde do
          sistema</label
        >
        <label
          ><input v-model="dashboardWidgets.quickActions" type="checkbox" />
          Atalhos rápidos</label
        >
        <label
          ><input v-model="dashboardWidgets.modules" type="checkbox" /> Módulos
          do projeto</label
        >
        <label
          ><input v-model="dashboardWidgets.recentEvents" type="checkbox" />
          Últimos eventos</label
        >
        <label
          ><input v-model="dashboardWidgets.charts" type="checkbox" />
          Gráficos</label
        >
        <label v-if="desktopAgent() && session.can('sync:view')">
          <input v-model="dashboardWidgets.fiscal" type="checkbox" />
          Documentos fiscais
        </label>
      </div>
      <div class="dashboard-customizer-actions">
        <button class="secondary" type="button" @click="resetDashboardWidgets">
          Restaurar padrão
        </button>
        <button
          class="primary"
          type="button"
          @click="dashboardCustomizerOpen = false"
        >
          Aplicar
        </button>
      </div>
    </section>

    <div v-if="error" class="alert error">{{ error }}</div>
    <div v-if="loading" class="muted-text">Carregando indicadores reais...</div>

    <FiscalOverview v-if="dashboardWidgets.fiscal && desktopAgent() && session.can('sync:view')" />

    <section v-if="dashboardWidgets.metrics" class="dashboard-metrics-grid">
      <DashboardMetricCard
        v-if="dashboardConfig.blocks.companyStats"
        title="Empresas"
        :value="Number(stats.empresas || 0)"
        subtitle="Empresas cadastradas"
        icon="building"
        status="info"
      />
      <DashboardMetricCard
        v-if="dashboardConfig.blocks.userStats"
        title="Usuários"
        :value="Number(stats.usuarios || 0)"
        subtitle="Usuários locais"
        icon="user"
        status="success"
      />
      <DashboardMetricCard
        title="Perfis"
        :value="Number(stats.perfis || 0)"
        subtitle="Perfis de acesso"
        icon="lock"
        status="neutral"
      />
      <DashboardMetricCard
        v-if="appFeatures.sync"
        title="Sync pendente"
        :value="snapshot?.counts.pending ?? Number(stats.sync_pendente || 0)"
        subtitle="Fila de sincronização"
        icon="sync"
        status="warning"
      />
      <DashboardMetricCard
        v-if="snapshot"
        title="Recebidos pelo Escritura"
        :value="snapshot.counts.delivered"
        subtitle="Documentos com protocolo"
        icon="file"
        status="success"
      />
      <DashboardMetricCard
        v-if="snapshot"
        title="Em revisão"
        :value="snapshot.reviews"
        subtitle="Revisão no escritório"
        icon="clipboard"
        status="warning"
      />
      <DashboardMetricCard
        v-if="appFeatures.logs"
        title="Logs de erro hoje"
        :value="Number(stats.logs_error_today || 0)"
        subtitle="Erros e críticos registrados hoje"
        icon="alert"
        :status="
          Number(stats.logs_error_today || 0) > 0 ? 'warning' : 'success'
        "
      />
      <DashboardMetricCard
        v-if="appFeatures.integrations"
        title="Integrações ativas"
        :value="Number(stats.integrations_active || 0)"
        :subtitle="`${Number(stats.integrations_total || 0)} integração(ões) cadastrada(s)`"
        icon="plug"
        status="info"
      />
    </section>

    <section class="dashboard-grid-main">
      <DashboardHealthPanel
        v-if="dashboardWidgets.health"
        :items="[
          {
            label: 'Banco de dados',
            value: `${projectConfig.database.driver.toUpperCase()} / ${String(stats.database_status || 'ok')}`,
            status: 'info',
          },
          {
            label: 'Modo de execução',
            value: projectConfig.app.mode,
            status: 'info',
          },
          {
            label: 'API interna',
            value: appFeatures.internalApi
              ? String(stats.internal_api_status || 'ativável')
              : 'desativada neste projeto',
            status: appFeatures.internalApi ? 'success' : 'neutral',
          },
          ...(snapshot
            ? [
                {
                  label: 'Monitor de documentos',
                  value: workerLabel,
                  status: 'info' as const,
                },
                {
                  label: 'Escritura',
                  value: networkLabel(snapshot.net),
                  status: 'info' as const,
                },
              ]
            : []),
          {
            label: 'Licenciamento',
            value: appFeatures.licensing
              ? 'ativo no template'
              : 'não utilizado',
            status: appFeatures.licensing ? 'info' : 'neutral',
          },
        ]"
      />
      <DashboardQuickActions
        v-if="dashboardWidgets.quickActions"
        :actions="quickActions"
      />
      <DashboardModuleStatus
        v-if="dashboardWidgets.modules"
        :modules="modules"
      />
      <DashboardRecentEvents
        v-if="dashboardWidgets.recentEvents"
        :rows="recentEvents"
      />
    </section>

    <section
      v-if="dashboardConfig.showCharts && dashboardWidgets.charts"
      class="dashboard-chart-grid"
    >
      <DashboardChartCard
        title="Entregas por dia"
        subtitle="Recibos do Escritura nos últimos sete dias"
      >
        <div
          v-if="days.length"
          class="demo-bars-chart"
          aria-label="Documentos entregues por dia"
        >
          <span
            v-for="d in days"
            :key="d.day"
            :style="{ '--h': (d.count / maxDay) * 100 + '%' }"
            :title="d.day + ' · ' + d.count"
            ><small
              >{{ d.day.slice(8) + "/" + d.day.slice(5, 7) }} ·
              {{ d.count }}</small
            ></span
          >
        </div>
        <span v-else class="muted">Aguardando dados da fila.</span>
      </DashboardChartCard>
      <DashboardChartCard
        title="Distribuição da fila"
        subtitle="Arquivos desta instalação"
      >
        <div v-if="snapshot" class="demo-donut-chart">
          <div
            class="demo-donut"
            :style="{
              background:
                'conic-gradient(var(--sidebar-active-text) ' +
                (snapshot.counts.total
                  ? (100 * snapshot.counts.delivered) / snapshot.counts.total
                  : 0) +
                '%, var(--border-color) 0)',
            }"
          >
            <strong>{{ snapshot.counts.total }}</strong
            ><small>arquivos</small>
          </div>
          <ul>
            <li v-for="part in queueParts" :key="part.name">
              <span class="dot" :class="part.tone"></span>{{ part.name }}
              <strong>{{ part.count }}</strong>
            </li>
          </ul>
        </div>
        <span v-else class="muted">Aguardando dados da fila.</span>
      </DashboardChartCard>
    </section>
    <section v-if="dashboardWidgets.fiscal && snapshot?.config && snapshot.origins?.length" class="card">
      <h2>Capturas por origem</h2>
      <p>{{ snapshot.company_name }} · {{ cnpj(snapshot.config.est) }}</p>
      <p>Última varredura {{ date(snapshot.scanned) }} · Último sinal do monitor {{ date(snapshot.heartbeat) }}</p>
      <table>
        <thead><tr><th>Origem</th><th>Última captura</th><th>Capturados</th><th>Enviados</th><th>Pendências</th><th>Erros</th></tr></thead>
        <tbody><tr v-for="item in snapshot.origins" :key="item.origin">
          <td>{{ item.origin }}</td><td>{{ date(item.last_capture) }}</td><td>{{ item.captured }}</td>
          <td>{{ item.delivered }}</td><td>{{ item.pending }}</td><td>{{ item.errors }}</td>
        </tr></tbody>
      </table>
      <RouterLink :to="{path:'/documentos',query:{situacao:'error'}}">Consultar arquivos para reenvio</RouterLink>
    </section>
  </div>
</template>
