<script setup>
import { computed, nextTick, ref, watch, onMounted, onActivated, onDeactivated, onUnmounted } from 'vue';
import AssistedBooks from '../components/AssistedBooks.vue';
import AssistedSync from '../components/AssistedSync.vue';
import AssistedOverview from '../components/AssistedOverview.vue';
import AssistedConference from '../components/AssistedConference.vue';
import AssistedDocumentDetail from '../components/AssistedDocumentDetail.vue';
import SectionTabs from '../components/SectionTabs.vue';
import AssistedServiceBooks from '../components/AssistedServiceBooks.vue';
import IntakeParameters from '../components/IntakeParameters.vue';
import IntegrationInbox from '../components/IntegrationInbox.vue';
import BaseModal from '../components/BaseModal.vue';
import Icon from '../components/Icon.vue';
import {
  api,
  can,
  captureContext,
  company,
  contextMatches,
  navigate,
  scope,
  state,
  useResource,
} from '../lib/workspace';
import { dateTime as time } from '../lib/assisted-presentation';
import '../styles/assisted.css';
import { useSuggestedCompetence } from '../lib/context-preferences.js';

const period = ref(state.period);
useSuggestedCompetence(state, period);
const env = ref('beta-producao'),
  source = ref('api'),
  channel = ref('all'),
  section = ref('overview');
const filtersOpen = ref(true);
const originLabels = {all:'Todas as origens', dfe:'DF-e', adn:'NFS-e Nacional · ADN', client:'Integração do cliente'};
const filterSummary = computed(() => [
  period.value ? period.value.split('-').reverse().join('/') : 'Sem competência',
  tab.value !== 'books' && (env.value === 'beta-producao' ? 'Produção' : 'Homologação'),
  comparisonTab.value && (source.value === 'api' ? 'API oficial' : 'API e extratos'),
  comparisonTab.value && originLabels[channel.value],
].filter(Boolean).join(' · '));
const booksTab = ref('books'), integrationTab = ref('inbox');
const sections = [
  { id: 'overview', label: 'Visão geral' }, { id: 'documents', label: 'Conferência' },
  { id: 'bookkeeping', label: 'Escrituração' }, { id: 'integrations', label: 'Integrações' },
];
const booksTabs = [{ id: 'books', label: 'Escriturado' }, { id: 'service-books', label: 'Serviços e ISS' }];
const integrationTabs = computed(() => [
  ...(can('fiscal.imports', 'read') ? [{ id: 'inbox', label: 'Recepção de integrações' }] : []),
  { id: 'sync', label: 'Sincronização' },
  ...(can('fiscal.parameters', 'read') ? [{ id: 'models', label: 'Modelos e leiautes' }] : []),
]);
const tab = computed(() => {
  if (section.value === 'bookkeeping') return booksTab.value;
  if (section.value === 'integrations') return integrationTabs.value.some(item => item.id === integrationTab.value) ? integrationTab.value : 'sync';
  return section.value;
});
const comparisonTab = computed(() => ['overview', 'documents'].includes(tab.value));
const query = ref(''),
  status = ref(''),
  direction = ref(''),
  page = ref(1),
  dialog = ref('');
const selected = ref(null), history = ref(null), detailError = ref('');
const conference = ref(null), detailPanel = ref(null), sectionTabs = ref(null), actionsMenu = ref(null);
let detailRevision = 0, priorityKey = '';
const kind = ref('xml'),
  file = ref(null),
  busy = ref(false),
  message = ref('');
const settings = ref({}),
  hosts = ref('');
const job = ref(null),
  ticket = ref(''),
  service = ref('debito');
const initial = { rows: [], totals: {}, count: 0, jobs: [], last: null };
const { data, loading, error, reload } = useResource(async () => {
  if (!state.companyId || !period.value || (!comparisonTab.value && tab.value !== 'sync')) return initial;
  const params = new URLSearchParams({
    env: env.value,
    period: period.value,
    query: tab.value === 'documents' ? query.value : '',
    status: tab.value === 'documents' ? status.value : '',
    direction: tab.value === 'documents' ? direction.value : '',
    overview: String(tab.value === 'overview'),
    page: tab.value === 'documents' ? page.value : 1,
    source: source.value,
    channel: channel.value,
  });
  return api(scope('/assisted?' + params));
}, initial);
const book = useResource(async () => {
  if (tab.value !== 'books' || !state.companyId) return [];
  return (await api(scope('/assessments?period=' + period.value))).filter((row) =>
    ['ibs', 'cbs', 'iss'].includes(row.tax),
  );
}, []);
const lastReturn = computed(() => time(data.value.last));
const editable = computed(() => can('fiscal.assessments', 'create') && !!state.companyId);
let revision = 0,
  timer, searchTimer;
function close() {
  settings.value = {};
  hosts.value = '';
  dialog.value = '';
  file.value = null;
  message.value = '';
  revision++;
}
watch(
  () => [state.companyId, env.value, period.value, source.value, channel.value],
  () => {
    close();
    closeDetail();
    priorityKey = '';
    busy.value = false;
    page.value = 1;
    data.value = initial;
    book.data.value = [];
    if (tab.value === 'books') book.reload();
  },
  { flush: 'sync' },
);
watch([query, status, direction], () => { page.value = 1; });
watch(query, () => {
  clearTimeout(searchTimer);
  if(tab.value === 'documents') searchTimer = setTimeout(reload, 220);
});
watch(() => [tab.value, env.value, period.value, source.value, channel.value,
  ...(tab.value === 'documents' ? [status.value, direction.value, page.value] : [])],
  () => { clearTimeout(searchTimer); if (comparisonTab.value || tab.value === 'sync') reload(); },
  { flush: 'post' });

watch(tab, () => {
  close();
  if (tab.value !== 'documents') closeDetail();
  if (tab.value === 'books') book.reload();
});
watch(data, (result) => {
  if (tab.value !== 'documents') return;
  if (priorityKey) {
    const item = result.rows.find(row => row.doc === priorityKey);
    priorityKey = '';
    if (item) inspect(item);
  } else if (selected.value) {
    const item = result.rows.find(row => row.doc === selected.value.doc);
    if (item) selected.value = item;
    else closeDetail();
  }
}, { flush: 'post' });
watch(() => [state.tab,state.assistedServices], () => {
  if (state.tab==='assisted' && state.assistedServices===state.companyId) {
    state.assistedServices=null;
    section.value='bookkeeping';
    booksTab.value='service-books';
    env.value='beta-producao';
  }
},{immediate:true});
function tick() {
  if (!document.hidden && !loading.value && !busy.value && !dialog.value && !selected.value && (comparisonTab.value || tab.value === 'sync')) reload();
}
function startTimer() {
  clearInterval(timer);
  timer = setInterval(tick, 5000);
}
onMounted(startTimer);
onActivated(startTimer);
onDeactivated(() => {
  clearTimeout(searchTimer);
  clearInterval(timer);
  close();
  closeDetail();
  priorityKey = '';
});
onUnmounted(() => { clearInterval(timer); clearTimeout(searchTimer); });
function openConference(nextDirection, nextStatus) {
  priorityKey = '';
  query.value = '';
  status.value = nextStatus;
  direction.value = nextDirection;
  page.value = 1;
  section.value = 'documents';
  nextTick(() => sectionTabs.value?.focusTab('documents'));
}
function openPriority(row) {
  openConference('', '');
  priorityKey = row.doc;
  query.value = row.doc;
}
function openHistory() {
  integrationTab.value = 'sync';
  section.value = 'integrations';
  nextTick(() => sectionTabs.value?.focusTab('integrations'));
}
let scrollBeforeDocument = null;
function closeDetail(restoreFocus = false) {
  const key = selected.value?.doc;
  selected.value = null;
  detailRevision++;
  history.value = null;
  detailError.value = '';
  if (restoreFocus && key) {
    const position = scrollBeforeDocument;
    nextTick(() => conference.value?.focusDocument(key, position));
  }
  scrollBeforeDocument = null;
}
async function inspect(row) {
  const position = conference.value?.scrollPosition();
  closeDetail();
  scrollBeforeDocument = position;
  selected.value = row;
  const request = detailRevision;
  nextTick(() => detailPanel.value?.focus());
  try {
    const result = await api(scope('/assisted/history?' + new URLSearchParams({ env: env.value, doc: row.doc })));
    if (request === detailRevision) history.value = result;
  } catch (error) {
    if (request === detailRevision) detailError.value = error.message;
  }
}
function openJobAction(action, id) {
  job.value = id;
  ticket.value = '';
  open(action);
}
function openAction(which) {
  actionsMenu.value.open = false;
  actionsMenu.value.querySelector('summary').focus();
  open(which);
}
async function configure() {
  open('settings');
  const seq = revision;
  busy.value = true;
  try {
    const v = await api(scope('/assisted/settings?env=' + env.value));
    if (seq !== revision) return;
    settings.value = {
      ...v,
      client_id: '',
      client_secret: '',
      consumer: v.consumer || '',
      api_url:
        v.api_url ||
        (env.value === 'beta-producao' ? 'https://api.receitafederal.gov.br/apuracao-cbs/v2' : ''),
      token_url: v.token_url || 'https://api.receitafederal.gov.br/token',
      services: v.services || [],
    };
    hosts.value = (v.download_hosts || []).join(', ');
  } catch (e) {
    if (seq === revision) message.value = e.message;
  } finally {
    if (seq === revision) busy.value = false;
  }
}
async function send() {
  if (busy.value) return;
  const ctx = captureContext(),
    seq = revision;
  busy.value = true;
  message.value = '';
  try {
    if (dialog.value === 'ibs') {
      await api(scope('/assisted/ibs/enable?env=' + env.value), { method: 'POST', context: ctx, body: {} });
    } else if (dialog.value === 'settings') {
      await api(scope('/assisted/settings?env=' + env.value), {
        method: 'PUT',
        context: ctx,
        body: {
          ...settings.value,
          download_hosts: hosts.value
            .split(',')
            .map((x) => x.trim())
            .filter(Boolean),
        },
      });
    } else if (dialog.value === 'upload') {
      if (!file.value || file.value.size > 8388608) throw new Error('Selecione um arquivo de até 8 MiB.');
      const form = new FormData();
      form.append('file', file.value);
      await api(scope('/assisted/files?' + new URLSearchParams({ env: env.value, kind: kind.value })), {
        method: 'POST',
        body: form,
        context: ctx,
      });
    } else if (dialog.value === 'release') {
      await api(scope('/assisted/requests/' + job.value + '/release'), {
        method: 'POST',
        body: { reason: ticket.value },
        context: ctx,
      });
    } else if (dialog.value === 'recover') {
      await api(scope('/assisted/requests/' + job.value + '/recover'), {
        method: 'POST',
        body: { ticket: ticket.value },
        context: ctx,
      });
    } else {
      await api(scope('/assisted/requests'), {
        method: 'POST',
        body: { env: env.value, kind: service.value },
        context: ctx,
      });
    }
    if (seq === revision && contextMatches(ctx)) {
      const imported = dialog.value === 'upload' && kind.value !== 'xml';
      close();
      if (imported) source.value = 'all';
      await reload();
    }
  } catch (e) {
    if (seq === revision) message.value = e.message;
  } finally {
    busy.value = false;
  }
}
function open(which) {
  close();
  dialog.value = which;
}
const titles = {
  release: 'Encerrar tentativa incerta',
  ibs: 'Habilitar integração IBS',
  settings: 'Integração CBS da empresa',
  upload: 'Importar evidência',
  sync: 'Solicitar consulta à Receita',
  recover: 'Recuperar solicitação',
};
</script>

<template>
  <div class="view rtc" :class="{ 'rtc-document-open': tab === 'documents' && selected }">
    <header class="view-heading">
      <div>
        <h1>Apuração assistida</h1>
        <p>{{ company?.name || 'Selecione uma empresa' }}<span v-if="company"> · {{ company.tax_id }}</span></p>
      </div>
      <details v-if="editable" ref="actionsMenu" class="rtc-actions-menu"
        @keydown.esc.stop="actionsMenu.open = false; actionsMenu.querySelector('summary').focus()">
        <summary class="button outline">Ações da apuração <Icon name="down" :size="15" /></summary>
        <div class="panel rtc-actions-list">
          <button class="text-button" type="button" @click="openAction('upload')"><Icon name="import" :size="15"/> Importar arquivo</button>
          <button class="text-button" type="button" @click="openAction('sync')"><Icon name="refresh" :size="15"/> Consultar CBS</button>
        </div>
      </details>
    </header>
    <SectionTabs ref="sectionTabs" id="rtc" label="Apuração assistida" v-model="section" :tabs="sections" />
    <div :id="'rtc-panel-' + section" role="tabpanel" :aria-labelledby="'rtc-tab-' + section">
    <SectionTabs v-if="section === 'bookkeeping'" id="rtc-books" label="Escrituração"
      v-model="booksTab" :tabs="booksTabs" />
    <SectionTabs v-if="section === 'integrations'" id="rtc-integrations" label="Integrações"
      :model-value="tab" :tabs="integrationTabs" @update:model-value="integrationTab = $event" />
    <section v-if="tab !== 'models'" class="panel rtc-filter-panel" aria-label="Filtros da apuração">
      <button type="button" class="rtc-filter-toggle" :aria-expanded="filtersOpen" aria-controls="rtc-filter-fields"
        @click="filtersOpen=!filtersOpen"><Icon name="filter" :size="15"/>Filtros do período
        <small v-if="!filtersOpen">{{ filterSummary }}</small><Icon :name="filtersOpen ? 'down' : 'right'" :size="14"/>
      </button>
      <div id="rtc-filter-fields" v-show="filtersOpen" class="rtc-controls">
      <label>Competência<input type="month" v-model="period" /></label>
      <label v-if="tab !== 'books'">Ambiente
        <select v-model="env" aria-label="Ambiente">
          <option value="beta-producao">Produção · CBS</option>
          <option value="piloto-producao-restrita">Homologação</option>
        </select>
      </label>
      <template v-if="comparisonTab">
        <label class="rtc-position-filter">Posições fiscais
          <select v-model="source" aria-label="Posições fiscais">
            <option value="api">API oficial</option>
            <option value="all">API e extratos</option>
          </select>
        </label>
        <label>Origem dos documentos
          <select v-model="channel" aria-label="Origem dos documentos">
            <option value="all">Todas as origens</option>
            <option value="dfe">Recebidos pelo DF-e</option>
            <option value="adn">NFS-e Nacional · ADN</option>
            <option value="client">Integração do cliente</option>
          </select>
        </label>
      </template>
      <div v-if="comparisonTab || tab === 'sync'" class="rtc-last-return">
        <Icon name="clock" :size="16"/>
        <div><small>Último retorno CBS via API · empresa e ambiente</small><strong>{{ lastReturn }}</strong></div>
      </div>
      </div>
    </section>
    <p v-if="error && (comparisonTab || tab === 'sync')" class="message error" role="alert">{{ error }}</p>
    <template v-if="comparisonTab">
      <div v-if="!company" class="panel rtc-empty">
        <Icon name="building" :size="18"/> Selecione uma empresa para iniciar a conferência.
      </div>
      <template v-else-if="tab === 'overview'">
        <AssistedOverview v-if="data.distribution && !error" :data="data"
          @filter="openConference" @inspect="openPriority" @history="openHistory" />
        <div v-else-if="loading" class="panel rtc-empty" role="status">
          <Icon name="loading" :size="18"/> Carregando visão geral…
        </div>
        <button v-else-if="error" class="button" type="button" @click="reload">Tentar novamente</button>
      </template>
      <div v-else class="rtc-conference"
        @keydown.esc="selected && closeDetail(true)">
        <AssistedConference ref="conference" :data="data" :loading="loading" :error="error" :selected="selected?.doc"
          v-model:query="query" v-model:status="status" v-model:direction="direction" v-model:page="page"
          @inspect="inspect" />
        <AssistedDocumentDetail v-if="selected" ref="detailPanel" :row="selected" :history="history"
          :error="detailError" :company-id="company.id" :env="env" :export-allowed="can('fiscal.assessments', 'export')"
          @close="closeDetail(true)" />
        <aside v-else class="panel rtc-detail-empty">
          <Icon name="file" :size="24" />
          <h2>Detalhe do documento</h2>
          <p class="rtc-note">Selecione um documento na lista para conferir valores e histórico.</p>
        </aside>
      </div>
    </template>
    <div v-else :id="(section === 'bookkeeping' ? 'rtc-books-panel-' : 'rtc-integrations-panel-') + tab"
      role="tabpanel" :aria-labelledby="(section === 'bookkeeping' ? 'rtc-books-tab-' : 'rtc-integrations-tab-') + tab">
    <IntakeParameters v-if="tab === 'models'"/>
    <IntegrationInbox v-if="tab === 'inbox'" :env="env" :period="period"/>
    <AssistedServiceBooks v-if="tab === 'service-books'" :period="period" :env="env" />
    <AssistedBooks v-if="tab === 'books'" :period="period" :rows="book.data.value"
      :loading="book.loading.value" :error="book.error.value" @open-assessments="navigate('assessments')" />
    <AssistedSync v-if="tab === 'sync'" :data="data" :editable="editable" :configurable="can('system.companies', 'edit')"
      @request-action="openJobAction" @enable-ibs="open('ibs')" @configure="configure" />
    </div>
    </div>
    <BaseModal
      v-if="dialog"
      :title="titles[dialog]"
      :subtitle="company?.name"
      @close="close"
    >
      <p v-if="message" class="message error" role="alert">{{ message }}</p>
      <div v-if="dialog === 'settings'" class="form-grid">
        <label>Titular da credencial (CPF/CNPJ)<input v-model="settings.consumer" autocomplete="off" /></label
        ><label
          >Intervalo automático<select v-model.number="settings.interval">
            <option :value="0">Somente manual</option>
            <option :value="8">8 horas</option>
            <option :value="12">12 horas</option>
            <option :value="24">24 horas</option>
          </select></label
        ><label
          >Client ID<input
            v-model="settings.client_id"
            :placeholder="settings.configured ? 'Manter atual' : ''"
            autocomplete="off" /></label
        ><label
          >Client secret<input
            type="password"
            v-model="settings.client_secret"
            :placeholder="settings.configured ? 'Manter atual' : ''"
            autocomplete="new-password" /></label
        ><label>URL de autenticação<input type="url" v-model="settings.token_url" /></label
        ><label>URL base da API no ambiente<input type="url" v-model="settings.api_url" /></label
        ><label class="span-2"
          >Hosts de download autorizados, separados por vírgula<input v-model="hosts" /></label
        ><label
          ><input type="checkbox" value="pagamento" v-model="settings.services" /> Pagamentos habilitados pela
          Receita</label
        ><label
          ><input type="checkbox" value="recolhimento" v-model="settings.services" /> Recolhimentos
          habilitados pela Receita</label
        >
      </div>
      <div v-else-if="dialog === 'upload'" class="form-grid">
        <label
          >Conteúdo<select v-model="kind">
            <option value="xml">XML de documento ou cancelamento</option>
            <option value="debito">Débitos CBS</option>
            <option value="credito">Créditos CBS</option>
            <option value="pagamento">Pagamentos CBS</option>
            <option value="recolhimento">Recolhimentos CBS</option>
            <option value="ibs">Extrato de movimentos IBS</option>
          </select></label
        ><label
          >Arquivo<input
            type="file"
            :accept="kind === 'xml' ? '.xml' : kind === 'ibs' ? '.json,.zip' : '.json'"
            @change="file = $event.target.files[0]"
        /></label>
      </div>
      <p v-else-if="dialog === 'ibs'">
        Solicitar a habilitação do webhook configurado para esta empresa junto ao CGIBS no ambiente
        selecionado.
      </p>
      <label v-else-if="dialog === 'release'"
        >Comprovação de que a Receita não abriu a solicitação<textarea v-model="ticket"></textarea>
      </label>
      <label v-else-if="dialog === 'recover'">Tíquete da Receita<input v-model="ticket" /></label>
      <label v-else
        >Serviço CBS<select v-model="service">
          <option value="debito">Débitos</option>
          <option value="credito">Créditos</option>
          <option value="pagamento">Pagamentos</option>
          <option value="recolhimento">Recolhimentos como adquirente</option>
        </select></label
      >
      <template #footer
        ><button class="button" @click="close">Fechar</button
        ><button class="button primary" :disabled="busy" @click="send">
          {{
            dialog === 'release'
              ? 'Encerrar tentativa'
              : dialog === 'ibs'
                ? 'Habilitar'
                : dialog === 'settings'
                  ? 'Salvar'
                  : dialog === 'upload'
                    ? 'Importar'
                    : dialog === 'sync'
                      ? 'Solicitar'
                      : 'Recuperar'
          }}
        </button></template
      >
    </BaseModal>
  </div>
</template>
<style scoped>
.rtc .view-heading { margin-bottom: 16px; }
.rtc-header-actions { flex-wrap: wrap; }
.rtc-filter-panel { margin-bottom:12px; }
.rtc-filter-toggle { display:flex;align-items:center;gap:8px;background:transparent;border:0;color:var(--primary);font-weight:600;padding:10px 14px;text-align:left;width:100%; }
.rtc-filter-toggle > svg:last-child { margin-left:auto; }
.rtc-filter-toggle small { font-weight:normal;color:var(--muted); }
.rtc-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 10px 12px;
  padding: 0 14px 12px;
}
.rtc-controls label { flex: 0 1 190px; }
.rtc-controls label:first-child { flex-basis: 158px; }
.rtc-controls .rtc-position-filter { flex-basis: 210px; }
.rtc-last-return {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--muted);
  margin-left: auto;
  min-height: 36px;
}
.rtc-last-return small, .rtc-last-return strong { display: block; }
.rtc-last-return strong { color: var(--primary); font-size: 12px; }
@media (max-width: 980px) {
  .rtc-controls label { flex: 1 1 160px; }
  .rtc-controls label:first-child { flex: 1 1 150px; }
  .rtc-controls .rtc-position-filter { flex-basis: 160px; }
  .rtc-last-return { margin-left: 0; }
}
@media (max-width: 490px) {
  .rtc .view-heading { align-items: flex-start; flex-wrap: wrap; gap: 10px; }
}
</style>
