<script setup>
import { computed, ref, watch, onMounted, onActivated, onDeactivated, onUnmounted } from 'vue';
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
import { money } from '../lib/format';
import { useSuggestedCompetence } from '../lib/context-preferences.js';

const period = ref(state.period);
useSuggestedCompetence(state, period);
const env = ref('beta-producao'),
  source = ref('api'),
  channel = ref('all'),
  tab = ref('documents');
const query = ref(''),
  status = ref(''),
  page = ref(1),
  dialog = ref(''),
  key = ref('');
const detail = ref(null),
  kind = ref('xml'),
  file = ref(null),
  busy = ref(false),
  message = ref('');
const settings = ref({}),
  hosts = ref('');
const job = ref(null),
  ticket = ref(''),
  service = ref('debito');
const statuses = [
  'Diferença de valor',
  'Aguardando CBS',
  'Valores coincidentes',
  'Somente no extrato',
  'Sem destaque comparável',
  'Conflito de versões',
  'Cancelamento recebido',
  'Evento de NFS-e em revisão',
  'Conferir natureza',
];
const tabs = computed(() => [
  ['documents', 'Documentos e Fisco', 'documents'],
  ['books', 'Escriturado', 'book'],
  ['service-books', 'Serviços e ISS', 'receipt'],
  ...(can('fiscal.imports', 'read') ? [['inbox', 'Recepção de integrações', 'import']] : []),
  ['sync', 'Sincronização', 'refresh'],
  ...(can('fiscal.parameters', 'read') ? [['models', 'Modelos e leiautes', 'layers']] : []),
]);
const initial = { rows: [], totals: {}, count: 0, jobs: [], last: null };
const { data, loading, error, reload } = useResource(async () => {
  if (!state.companyId || !period.value) return initial;
  const params = new URLSearchParams({
    env: env.value,
    period: period.value,
    query: query.value,
    status: status.value,
    page: page.value,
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
const units = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'medium' });
const time = (value) => (value ? units.format(new Date(value)) : 'Sem consulta concluída');
const value = (n) => (n == null ? '—' : money(n));
const number = new Intl.NumberFormat('pt-BR');
const lastReturn = computed(() => time(data.value.last));
const pages = computed(() => Math.max(1, Math.ceil(data.value.count / 50)));
function statusTone(status) {
  if (['Diferença de valor', 'Conflito de versões', 'Cancelamento recebido'].includes(status)) return 'error';
  if (status === 'Valores coincidentes') return 'success';
  if (status === 'Aguardando CBS' || status === 'Somente no extrato') return 'neutral';
  return 'warning';
}
const totals = computed(() => data.value.totals || {});
const bookLabel = (item) =>
  (({ booked: 'Escriturado', pending: 'Pendente', reviewed: 'Revisado', cancelado: 'Cancelado' })[
    item.status
  ] || item.status) +
  ' · ' +
  item.period;
const editable = computed(() => can('fiscal.assessments', 'create') && !!state.companyId);
let revision = 0,
  timer;
function close() {
  settings.value = {};
  hosts.value = '';
  dialog.value = '';
  file.value = null;
  detail.value = null;
  message.value = '';
  revision++;
}
watch(
  () => [state.companyId, env.value, period.value, source.value, channel.value],
  () => {
    close();
    busy.value = false;
    page.value = 1;
    data.value = initial;
    book.data.value = [];
    reload();
    book.reload();
  },
  { flush: 'sync' },
);
watch([query, status], () => {
  if (page.value === 1) reload();
  else page.value = 1;
});
watch(page, reload);
watch(tab, () => {
  close();
  if (tab.value === 'books') book.reload();
});
watch(() => [state.tab,state.assistedServices], () => {
  if (state.tab==='assisted' && state.assistedServices===state.companyId) {
    state.assistedServices=null;
    tab.value='service-books';
    env.value='beta-producao';
  }
},{immediate:true});
function tick() {
  if (!document.hidden && !loading.value && !busy.value && !dialog.value && ['documents','sync'].includes(tab.value)) reload();
}
function startTimer() {
  clearInterval(timer);
  timer = setInterval(tick, 5000);
}
onMounted(startTimer);
onActivated(startTimer);
onDeactivated(() => {
  clearInterval(timer);
  close();
});
onUnmounted(() => clearInterval(timer));
async function inspect(row) {
  close();
  const seq = revision;
  dialog.value = 'evidence';
  key.value = row.doc;
  try {
    const result = await api(
      scope('/assisted/history?' + new URLSearchParams({ env: env.value, doc: row.doc })),
    );
    if (seq === revision) detail.value = result;
  } catch (e) {
    if (seq === revision) message.value = e.message;
  }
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
  evidence: 'Histórico do documento',
};
</script>

<template>
  <div class="view rtc">
    <header class="view-heading">
      <div>
        <h1>Apuração assistida</h1>
        <p>{{ company?.name || 'Selecione uma empresa' }}<span v-if="company"> · {{ company.tax_id }}</span></p>
      </div>
      <div v-if="editable" class="actions rtc-header-actions">
        <button class="button outline" @click="open('upload')"><Icon name="import" :size="15"/> Importar arquivo</button>
        <button class="button primary" @click="open('sync')"><Icon name="refresh" :size="15"/> Consultar CBS</button>
      </div>
    </header>
    <nav class="segmented rtc-tabs" aria-label="Apuração assistida">
      <button v-for="[id, label, icon] in tabs" :key="id" type="button"
        :class="{selected: tab === id}" :aria-pressed="tab === id" @click="tab = id">
        <Icon :name="icon" :size="15"/> {{ label }}
      </button>
    </nav>
    <section v-if="tab !== 'models'" class="panel rtc-controls" aria-label="Filtros da apuração">
      <label>Competência<input type="month" v-model="period" /></label>
      <label v-if="tab !== 'books'">Ambiente
        <select v-model="env">
          <option value="beta-producao">Produção · CBS</option>
          <option value="piloto-producao-restrita">Homologação</option>
        </select>
      </label>
      <template v-if="tab === 'documents'">
        <label class="rtc-position-filter">Posições fiscais
          <select v-model="source">
            <option value="api">API oficial</option>
            <option value="all">API e extratos</option>
          </select>
        </label>
        <label>Origem dos documentos
          <select v-model="channel">
            <option value="all">Todas as origens</option>
            <option value="dfe">Recebidos pelo DF-e</option>
            <option value="adn">NFS-e Nacional · ADN</option>
            <option value="client">Integração do cliente</option>
          </select>
        </label>
      </template>
      <div v-if="tab === 'documents' || tab === 'sync'" class="rtc-last-return">
        <Icon name="clock" :size="16"/>
        <div><small>Último retorno CBS via API</small><strong>{{ lastReturn }}</strong></div>
      </div>
    </section>
    <p v-if="error && (tab === 'documents' || tab === 'sync')" class="message error" role="alert">{{ error }}</p>
    <template v-if="tab === 'documents' && company">
      <section class="rtc-metrics" aria-label="Resumo da conferência">
        <div class="panel">
          <h2><Icon name="documents" :size="16"/> Destaque nos XMLs pendentes</h2>
          <dl>
            <dt>CBS emitida</dt>
            <dd>{{ value(totals.xml_issued) }}</dd>
            <dt>CBS recebida</dt>
            <dd>{{ value(totals.xml_received) }}</dd>
            <dt>IBS emitido</dt>
            <dd>{{ value(totals.ibs_issued) }}</dd>
            <dt>IBS recebido</dt>
            <dd>{{ value(totals.ibs_received) }}</dd>
          </dl>
        </div>
        <div class="panel">
          <h2><Icon name="bank" :size="16"/> CBS nos retornos</h2>
          <dl>
            <dt>Saldo devedor observado</dt>
            <dd>{{ value(totals.due) }}</dd>
            <dt>Crédito apropriado</dt>
            <dd>{{ value(totals.appropriated) }}</dd>
            <dt>Pagamentos · principal</dt>
            <dd>{{ value(totals.payments) }}</dd>
            <dt>RAD como adquirente</dt>
            <dd>{{ value(totals.collections) }}</dd>
          </dl>
        </div>
        <div class="panel">
          <h2><Icon name="checks" :size="16"/> Conferência</h2>
          <dl>
            <dt>Documentos e referências</dt>
            <dd>{{ number.format(totals.documents ?? 0) }}</dd>
            <dt>Diferenças de valor</dt>
            <dd :class="{negative: totals.differences > 0}">{{ number.format(totals.differences ?? 0) }}</dd>
            <dt>IBS · movimento do débito em aberto</dt>
            <dd>{{ value(totals.ibs_change) }}</dd>
          </dl>
        </div>
      </section>
      <section class="panel rtc-results" aria-labelledby="rtc-documents">
        <div class="rtc-results-toolbar">
          <div class="rtc-results-title">
            <h2 id="rtc-documents">Conferência por documento</h2>
            <p>{{ number.format(data.count) }} {{ data.count === 1 ? 'registro' : 'registros' }}</p>
          </div>
          <label>Documento<input type="search" v-model="query" maxlength="120" placeholder="Número ou chave" /></label>
          <label>Situação da conferência
            <select v-model="status">
              <option value="">Todas</option>
              <option v-for="s in statuses" :key="s">{{ s }}</option>
            </select>
          </label>
          <button v-if="query || status" type="button" class="button" @click="query = ''; status = ''">Limpar filtros</button>
        </div>
        <div class="table-scroll rtc-grid" tabindex="0" role="region" aria-label="Valores fiscais por documento">
          <table>
            <thead>
              <tr>
                <th rowspan="2" scope="col">Documento</th>
                <th rowspan="2" scope="col">Direção</th>
                <th colspan="4" scope="colgroup" class="rtc-tax-group">CBS</th>
                <th colspan="2" scope="colgroup" class="rtc-tax-group">IBS</th>
                <th rowspan="2" scope="col">Escrituração</th>
                <th rowspan="2" scope="col">Conferência</th>
              </tr>
              <tr>
                <th scope="col" class="right">XML</th>
                <th scope="col" class="right">Calculada</th>
                <th scope="col" class="right">Débito no retorno</th>
                <th scope="col" class="right">Crédito apurado</th>
                <th scope="col" class="right">XML</th>
                <th scope="col" class="right">Calculado</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in data.rows" :key="r.doc">
                <td>
                  <button class="text-button" :title="'Abrir histórico · ' + r.doc" @click="inspect(r)">
                    {{ r.number || r.doc.slice(-14) }}
                  </button>
                  <div v-if="r.from_dfe || r.from_adn || r.from_client" class="rtc-origins">
                    <span v-if="r.from_dfe" class="badge neutral">DF-e</span>
                    <span v-if="r.from_adn" class="badge neutral">ADN</span>
                    <span v-if="r.from_client" class="badge neutral" title="Integração do cliente">Cliente</span>
                  </div>
                </td>
                <td>{{ r.direction === 'emitido' ? 'Emitido' : r.direction === 'recebido' ? 'Recebido' : r.direction || '—' }}</td>
                <td class="money right">{{ value(r.xml_cbs) }}</td>
                <td class="money right">{{ value(r.estimated_cbs) }}</td>
                <td class="money right">{{ value(r.debit) }}</td>
                <td class="money right">{{ value(r.credit) }}</td>
                <td class="money right">{{ value(r.xml_ibs) }}</td>
                <td class="money right">{{ value(r.estimated_ibs) }}</td>
                <td>{{ r.books?.map(bookLabel).join(', ') || '—' }}</td>
                <td><span v-if="r.status" class="badge" :class="statusTone(r.status)">{{ r.status }}</span></td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="!data.rows.length" class="rtc-empty" role="status">
          <Icon :name="loading ? 'loading' : 'search'" :size="18"/>
          {{ loading ? 'Consultando documentos…' : error ? 'A consulta falhou.' : 'Nenhum documento para os filtros selecionados.' }}
        </div>
        <div class="table-footer rtc-footer">
          <span><Icon name="info" :size="14"/> Os totais de XML pendente excluem documentos já escriturados. Uma chave pode reunir várias origens.</span>
          <div class="actions" aria-label="Paginação de documentos">
            <button class="button small" :disabled="page <= 1" @click="page--"><Icon name="left" :size="13"/> Anterior</button>
            <span class="nowrap">Página {{ page }} de {{ pages }}</span>
            <button class="button small" :disabled="page >= pages" @click="page++">Próxima <Icon name="right" :size="13"/></button>
          </div>
        </div>
      </section>
    </template>
    <div v-else-if="tab === 'documents'" class="panel rtc-empty">
      <Icon name="building" :size="18"/> Selecione uma empresa para iniciar a conferência.
    </div>
    <IntakeParameters v-if="tab === 'models'"/>
    <IntegrationInbox v-if="tab === 'inbox'" :env="env" :period="period"/>
    <AssistedServiceBooks v-if="tab === 'service-books'" :period="period" :env="env" />
    <section v-if="tab === 'books'" class="panel rtc-secondary">
      <div class="panel-heading">
        <h2>Memórias escrituradas da competência</h2>
        <button class="button outline" @click="navigate('assessments')">Abrir apurações e ajustes</button>
      </div>
      <p v-if="book.error.value" class="message error">{{ book.error.value }}</p>
      <div class="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Memória</th>
              <th>Tributo</th>
              <th>Débitos</th>
              <th>Créditos</th>
              <th>A recolher</th>
              <th>A transportar</th>
              <th>Revisão</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="a in book.data.value" :key="a.id">
              <td>#{{ a.id }}</td>
              <td>{{ a.tax.toUpperCase() }}</td>
              <td>{{ value(a.snapshot.debit_cents) }}</td>
              <td>{{ value(a.snapshot.credit_cents) }}</td>
              <td>{{ value(a.snapshot.payable_cents) }}</td>
              <td>{{ value(a.snapshot.carry_credit_cents) }}</td>
              <td>{{ a.stale ? 'Origem alterada' : 'Origem preservada' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="!book.data.value.length" class="rtc-empty">
        {{ book.loading.value ? 'Consultando…' : 'Nenhuma memória de CBS, IBS ou ISS nesta competência.' }}
      </p>
    </section>
    <section v-if="tab === 'sync'" class="rtc-sync">
      <section v-if="data.ibs_pending?.length" class="panel panel-body">
        <h2>Arquivos IBS pendentes</h2>
        <p v-for="p in data.ibs_pending" :key="p.request_id">
          {{ p.request_id }} · {{ p.received }} de {{ p.total }} partes recebidas · {{ p.detail }}
        </p>
      </section>
      <section class="panel rtc-secondary">
        <div class="panel-heading"><h2>Cobertura da CBS</h2></div>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Consulta CBS</th>
                <th>Último retorno</th>
                <th>Cobertura</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="s in data.services" :key="s.kind">
                <td>{{ s.kind }}</td>
                <td>{{ time(s.last) }}</td>
                <td>{{ s.coverage }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-if="!data.services?.length" class="rtc-empty">Nenhum retorno registrado neste ambiente.</p>
      </section>
      <section class="panel rtc-secondary">
        <div class="panel-heading">
          <h2>Consultas da empresa no ambiente</h2>
          <div v-if="can('system.companies', 'edit')" class="actions rtc-header-actions">
            <button class="button outline" @click="open('ibs')">Habilitar integração IBS</button>
            <button class="button outline" @click="configure">Configurar integração CBS</button>
          </div>
        </div>
        <p class="rtc-sync-note">
          O serviço da Receita define a janela incremental. A competência selecionada filtra a conferência
          local.
        </p>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Serviço</th>
                <th>Solicitada em</th>
                <th>Situação</th>
                <th>Tíquete</th>
                <th>Detalhe</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="j in data.jobs" :key="j.id">
                <td>{{ j.kind }}</td>
                <td>{{ time(j.created) }}</td>
                <td>{{ j.state }}</td>
                <td>{{ j.ticket || '—' }}</td>
                <td>
                  {{ j.detail }}
                  <button
                    v-if="editable && j.state === 'incerta'"
                    class="button small"
                    @click="
                      job = j.id;
                      ticket = '';
                      open('recover');
                    "
                  >
                    Informar tíquete
                  </button>
                  <button
                    v-if="editable && j.state === 'incerta'"
                    class="button small"
                    @click="
                      job = j.id;
                      ticket = '';
                      open('release');
                    "
                  >
                    Encerrar tentativa
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-if="!data.jobs.length" class="rtc-empty">Nenhuma consulta solicitada neste ambiente.</p>
      </section>
    </section>
    <BaseModal
      v-if="dialog"
      :title="titles[dialog]"
      :subtitle="company?.name"
      :wide="dialog === 'evidence'"
      @close="close"
    >
      <p v-if="message" class="message error" role="alert">{{ message }}</p>
      <template v-if="dialog === 'evidence'"
        ><p class="wrap-anywhere">{{ key }}</p>
        <div v-if="!detail && !message" class="rtc-empty" role="status"><Icon name="loading"/> Consultando histórico…</div>
        <p v-else-if="detail && !detail.length" class="rtc-empty">Nenhuma evidência disponível.</p>
        <section v-for="(d, i) in detail" :key="i" class="assessment-entry">
          <strong>{{ d.role }} · {{ d.origin }} · {{ d.period }}</strong>
          <p>{{ time(d.acquired) }} · {{ d.ticket || 'XML documental' }}</p>
          <dl>
            <template v-for="(v, k) in d.data" :key="k"
              ><dt>{{ k }}</dt>
              <dd>{{ typeof v === 'number' ? value(v) : (v ?? '—') }}</dd></template
            >
          </dl>
          <a
            v-if="can('fiscal.assessments', 'export')"
            :href="'/api' + scope('/assisted/files/' + d.id + '/original')"
            download
            >Baixar original</a
          >
        </section></template
      >
      <div v-else-if="dialog === 'settings'" class="form-grid">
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
        ><button v-if="dialog !== 'evidence'" class="button primary" :disabled="busy" @click="send">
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
.rtc-tabs { margin-bottom: 12px; }
.rtc-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 10px 12px;
  padding: 12px 14px;
  margin-bottom: 12px;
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
.rtc-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 12px;
}
.rtc-metrics .panel { padding: 12px 14px; }
.rtc h2 { font-size: 14px; }
.rtc-metrics h2 { display: flex; align-items: center; gap: 8px; color: var(--primary); }
.rtc dl {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 4px 12px;
  margin: 8px 0 0;
}
.rtc-metrics dl { font-size: 12px; }
.rtc-metrics dt { color: var(--muted); }
.rtc dd { margin: 0; font-variant-numeric: tabular-nums; font-weight: 600; }
.rtc-results-toolbar {
  display: flex;
  align-items: end;
  flex-wrap: wrap;
  gap: 10px 12px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--line);
}
.rtc-results-title { margin-right: auto; padding: 4px 0; }
.rtc-results-title p { color: var(--muted); font-size: 11px; margin-top: 3px; }
.rtc-results-toolbar label { flex: 0 1 188px; }
.rtc-grid table { min-width: 920px; }
.rtc-grid th, .rtc-grid td, .rtc-secondary th, .rtc-secondary td { padding: 7px 10px; }
.rtc-grid th:first-child, .rtc-grid td:first-child { padding-left: 14px; }
.rtc-grid th:last-child, .rtc-grid td:last-child { padding-right: 14px; }
.rtc-grid thead tr:nth-child(2) th { padding: 5px 10px; }
.rtc-grid .rtc-tax-group { text-align: center; background: #edf3f6; color: var(--primary); }
.rtc-grid .rtc-tax-group + .rtc-tax-group { border-left: 1px solid var(--line); }
.rtc-grid th.right, .rtc-grid td.right { text-align: right; }
.rtc-origins { display: flex; flex-wrap: wrap; gap: 3px; }
.rtc-origins .badge { padding: 2px 4px; }
.rtc-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 24px 14px;
  color: var(--muted);
  font-size: 12px;
}
.rtc-footer { padding: 8px 14px; flex-wrap: wrap; }
.rtc-footer > span { display: flex; align-items: center; gap: 6px; }
.rtc-footer .actions { margin-left: auto; }
.rtc-sync { display: grid; gap: 12px; }
.rtc-secondary .panel-heading { flex-wrap: wrap; padding: 12px 14px; }
.rtc-sync-note { padding: 0 14px 10px; color: var(--muted); font-size: 12px; }
@media (max-width: 980px) {
  .rtc-controls label { flex: 1 1 160px; }
  .rtc-controls label:first-child { flex: 1 1 150px; }
  .rtc-controls .rtc-position-filter { flex-basis: 160px; }
  .rtc-last-return { margin-left: 0; }
}
@media (max-width: 700px) {
  .rtc-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .rtc-grid thead tr:first-child th:first-child,
  .rtc-grid td:first-child { position: sticky; left: 0; z-index: 1; box-shadow: 1px 0 var(--line); }
  .rtc-grid td:first-child { background: #fff; }
  .rtc-results-title { flex-basis: 100%; }
  .rtc-results-toolbar label { flex: 1 1 134px; }
}
@media (max-width: 490px) {
  .rtc-metrics { grid-template-columns: minmax(0, 1fr); }
  .rtc .view-heading { align-items: flex-start; flex-wrap: wrap; gap: 10px; }
}
</style>
