<script setup lang="ts">
import { onMounted } from "vue";
import BasePage from "../../components/base/BasePage.vue";
import BaseSectionCard from "../../components/base/BaseSectionCard.vue";
import { isNativeMobileRuntime, isTauriRuntime } from "../../core/runtime/RuntimeProvider";
import { date, refresh, snapshot, workerLabel } from "../../modules/sincronizador/agent";
import { useSessionStore } from "../../stores/session";

const session = useSessionStore();
const desktop = isTauriRuntime() && !isNativeMobileRuntime();
onMounted(() => { if (desktop && session.can("sync:view")) void refresh(); });
</script>

<template>
  <BasePage title="Sincronização" subtitle="Acompanhe a fila de documentos desta instalação.">
    <div v-if="desktop && snapshot" class="dashboard-metrics-grid">
      <div class="kpi"><strong>Pendências</strong><span>{{ snapshot.counts.pending }}</span></div>
      <div class="kpi"><strong>Erros</strong><span>{{ snapshot.counts.error }}</span></div>
      <div class="kpi"><strong>Última entrega</strong><span>{{ date(snapshot.counts.last_delivery) }}</span></div>
      <div class="kpi"><strong>Monitor</strong><span>{{ workerLabel }}</span></div>
    </div>
    <BaseSectionCard title="Fila de sincronização">
      <template v-if="desktop && session.can('sync:view')">
        <p v-if="snapshot?.last">Último recibo do Escritura <strong>{{ snapshot.last.receipt }}</strong></p>
        <p v-else>Aguardando o primeiro recibo do Escritura.</p>
        <RouterLink class="secondary" to="/fila">Abrir fila e histórico</RouterLink>
      </template>
      <div v-else class="empty-state"><p>A fila de documentos requer acesso ao sincronizador na instalação desktop.</p></div>
    </BaseSectionCard>
  </BasePage>
</template>
