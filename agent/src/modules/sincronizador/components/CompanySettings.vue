<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import BasePage from "../../../components/base/BasePage.vue";
import SystemPage from "../../../pages/SystemPage.vue";
import DatabasePage from "../../../pages/optional/DatabasePage.vue";
import IntegrationPage from "../../../pages/optional/IntegrationPage.vue";
import InternalApiPage from "../../../pages/optional/InternalApiPage.vue";
import WebhookServicePage from "../../../pages/optional/WebhookServicePage.vue";
import WebSocketServicePage from "../../../pages/optional/WebSocketServicePage.vue";
import PairPage from "../pages/PairPage.vue";
import FoldersPage from "../pages/FoldersPage.vue";
import PreferencesPage from "../pages/PreferencesPage.vue";
import UpdatesPage from "../pages/UpdatesPage.vue";
import { cnpj, invoke, refresh, type Config } from "../agent";
import { desktopAgent, type CompanySection } from "../navigation";
import { getCompany } from "../../../services/crud";

const props = defineProps<{ companyId: number; section: string }>();
const router = useRouter();
const route = useRoute();
type Context = { name: string; establishment: string; bound: boolean; occupied: boolean; config: Config | null; recursive: boolean };
const context = ref<Context | null>(null);
const error = ref("");
let revision = 0;
async function load() {
  const request = ++revision;
  context.value = null;
  error.value = "";
  try {
    if (!desktopAgent()) {
      const record = await getCompany(props.companyId);
      if (request === revision) context.value = {name:String(record.nome), establishment:String(record.documento || ""),bound:false,occupied:false,config:null,recursive:false};
      return;
    }
    const result = await invoke<Context>("company_sync_context", { companyId: props.companyId });
    if (request === revision) context.value = result;
  } catch (reason) {
    if (request === revision) error.value = String(reason);
  }
}
watch(() => props.companyId, load, { immediate: true });
const panels = [
  { key: "conexao", label: "Vínculo com o Escritura", view: PairPage },
  { key: "pastas", label: "Pastas monitoradas", view: FoldersPage },
  { key: "origens", label: "Origens e tokens", view: PreferencesPage },
  { key: "monitor", label: "Monitor e serviço", view: PreferencesPage },
  { key: "integracoes", label: "Integrações externas", view: IntegrationPage },
  { key: "api", label: "API interna", view: InternalApiPage },
  { key: "webhook", label: "Webhooks", view: WebhookServicePage },
  { key: "websocket", label: "WebSocket", view: WebSocketServicePage },
  { key: "parametros", label: "Parâmetros da instalação", view: SystemPage },
  { key: "banco", label: "Banco de dados", view: DatabasePage },
  { key: "atualizacoes", label: "Atualizações", view: UpdatesPage },
] as const;
const available = computed(() => desktopAgent() ? panels : panels.filter(p => p.key === "integracoes"));
const selected = computed(() =>
  available.value.find(item => item.key === props.section && (context.value?.bound || item.key === "integracoes")) || available.value[0]
);
function navigate(section: CompanySection) {
  return router.replace({ path: route.path, query: { ...route.query, ...(route.path === "/empresas" ? {empresa:String(props.companyId)} : {}), configurar: section } });
}
async function paired() {
  await refresh();
  await load();
}
</script>

<template>
  <BasePage :title="context?.name || 'Configuração da empresa'" eyebrow="Cadastro de empresas" icon="building"
    :subtitle="context ? 'Estabelecimento ' + cnpj(context.establishment) : undefined">
    <template #actions><button class="secondary" @click="router.push('/empresas')">Voltar ao cadastro</button></template>
    <p v-if="error" role="alert" class="alert error">{{ error }}</p>
    <p v-else-if="!context" role="status">Carregando empresa…</p>
    <template v-else>
      <p v-if="context.occupied" role="status" class="sync-notice">O monitor desta instalação pertence a outro estabelecimento. As integrações externas desta empresa podem ser administradas aqui.</p>
      <label class="field sync-section-select">Configuração
        <select aria-label="Configuração" :value="selected.key" @change="navigate(($event.target as HTMLSelectElement).value as CompanySection)">
          <option v-for="panel in available" :key="panel.key" :value="panel.key" :disabled="!context.bound && panel.key !== 'conexao' && panel.key !== 'integracoes'">{{ panel.label }}</option>
        </select>
      </label>
      <component v-if="!context.occupied || selected.key === 'integracoes'" :is="selected.view" :key="companyId + ':' + selected.key"
        :company-id="companyId" :establishment="context.establishment" :bound="context.bound"
        :saved-config="context.config" :recursive-setting="context.recursive" :sources="selected.key === 'origens'" @paired="paired" />
    </template>
  </BasePage>
</template>
