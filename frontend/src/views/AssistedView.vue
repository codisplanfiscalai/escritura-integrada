<script setup>
import { computed, ref, watch, onMounted, onActivated, onDeactivated, onUnmounted } from 'vue';
import AssistedServiceBooks from '../components/AssistedServiceBooks.vue';
import IntakeParameters from '../components/IntakeParameters.vue';
import IntegrationInbox from '../components/IntegrationInbox.vue';
import BaseModal from '../components/BaseModal.vue';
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
const detail = ref([]),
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
  detail.value = [];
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
  page.value = 1;
  reload();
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
  if (!document.hidden && !loading.value && !busy.value && !dialog.value && !['books','service-books'].includes(tab.value)) reload();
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
        <div class="eyebrow">FISCAL</div>
        <h1>Apuração assistida</h1>
        <p>
          {{ company?.name || 'Selecione uma empresa' }} <span v-if="company">· {{ company.tax_id }}</span>
        </p>
      </div>
      <div class="actions">
        <button class="button outline" v-if="editable" @click="open('upload')">Importar arquivo</button
        ><button class="button primary" v-if="editable" @click="open('sync')">Consultar CBS</button>
      </div>
    </header>
    <div class="actions">
      <button
        v-for="t in [
          ['documents', 'Documentos e Fisco'],
          ['books', 'Escriturado'],
          ['service-books', 'Serviços e ISS'],
          ...(can('fiscal.imports','read') ? [['inbox','Recepção de integrações']] : []),
          ['sync', 'Sincronização'],
          ...(can('fiscal.parameters','read') ? [['models','Modelos e leiautes']] : []),
        ]"
        :key="t[0]"
        class="button"
        :class="{ primary: tab === t[0] }"
        :aria-pressed="tab === t[0]"
        @click="tab = t[0]"
      >
        {{ t[1] }}
      </button>
    </div>
    <section class="panel rtc-controls">
      <label>Competência<input type="month" v-model="period" /></label>
      <template v-if="tab !== 'books'"
        ><label
          >Ambiente<select v-model="env">
            <option value="beta-producao">Produção · CBS Beta</option>
            <option value="piloto-producao-restrita">Homologação · Piloto</option>
          </select></label
        >
        <label v-if="tab === 'documents'"
          >Posições fiscais<select v-model="source">
            <option value="api">Recebidas por API oficial</option>
            <option value="all">Incluir extratos importados</option>
          </select></label
        >
        <label v-if="tab === 'documents'">Origem dos documentos
          <select v-model="channel">
            <option value="all">Todas as origens</option>
            <option value="dfe">Recebidos pelo DF-e</option>
            <option value="adn">NFS-e Nacional · ADN</option>
            <option value="client">Integração do cliente</option>
          </select>
        </label>
        <span class="report-note"
          >Último retorno CBS via API<br /><strong>{{ time(data.last) }}</strong></span
        ></template
      >
    </section>
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <template v-if="tab === 'documents'">
      <section class="rtc-metrics">
        <div class="panel">
          <h2>Destaque nos XMLs pendentes</h2>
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
          <h2>CBS nos retornos</h2>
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
          <h2>Conferência</h2>
          <dl>
            <dt>Documentos e referências</dt>
            <dd>{{ totals.documents ?? 0 }}</dd>
            <dt>Diferenças de valor</dt>
            <dd>{{ totals.differences ?? 0 }}</dd>
            <dt>IBS · movimento do débito em aberto</dt>
            <dd>{{ value(totals.ibs_change) }}</dd>
          </dl>
        </div>
      </section>
      <p class="report-note">
        A mesma chave pode ter mais de uma origem. O total de XMLs pendentes exclui os documentos que já constam na escrituração. Os valores declarados permanecem visíveis para conferência.
      </p>
      <section class="panel">
        <div class="rtc-controls">
          <label>Documento<input type="search" v-model="query" placeholder="Número ou chave" /></label
          ><label
            >Conferência<select v-model="status">
              <option value="">Todas</option>
              <option v-for="s in statuses" :key="s">{{ s }}</option>
            </select></label
          ><span>{{ data.count }} registros</span>
        </div>
        <div class="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Documento</th>
                <th>Direção</th>
                <th>CBS XML</th>
                <th>CBS calculada pelo Escritura</th>
                <th>Débito CBS no retorno</th>
                <th>Crédito CBS apurado</th>
                <th>IBS XML</th>
                <th>IBS calculado pelo Escritura</th>
                <th>Escrituração</th>
                <th>Conferência</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in data.rows" :key="r.doc">
                <td>
                  <button class="text-button" @click="inspect(r)">{{ r.number || r.doc.slice(-14) }}</button>
                  <small v-if="r.from_dfe || r.from_adn || r.from_client" class="report-note dfe-origin"
                    >{{ [r.from_dfe && 'DF-e', r.from_adn && 'ADN', r.from_client && 'Integração do cliente'].filter(Boolean).join(' · ') }}</small>
                </td>
                <td>{{ r.direction || '—' }}</td>
                <td>{{ value(r.xml_cbs) }}</td>
                <td>{{ value(r.estimated_cbs) }}</td>
                <td>{{ value(r.debit) }}</td>
                <td>{{ value(r.credit) }}</td>
                <td>{{ value(r.xml_ibs) }}</td>
                <td>{{ value(r.estimated_ibs) }}</td>
                <td>{{ r.books?.map(bookLabel).join(', ') || '—' }}</td>
                <td>{{ r.status }}</td>
              </tr>
              <tr v-if="!data.rows.length">
                <td colspan="10">
                  {{ loading ? 'Consultando…' : 'Nenhum documento para os filtros selecionados.' }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="actions">
          <button class="button small" :disabled="page <= 1" @click="page--">Anterior</button
          ><span>Página {{ page }} de {{ Math.max(1, Math.ceil(data.count / 50)) }}</span
          ><button class="button small" :disabled="page * 50 >= data.count" @click="page++">Próxima</button>
        </div>
      </section>
    </template>
    <IntakeParameters v-if="tab === 'models'"/>
    <IntegrationInbox v-if="tab === 'inbox'" :env="env" :period="period"/>
    <AssistedServiceBooks v-if="tab === 'service-books'" :period="period" :env="env" />
    <section v-if="tab === 'books'" class="panel">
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
      <p v-if="!book.data.value.length">
        {{ book.loading.value ? 'Consultando…' : 'Nenhuma memória de CBS, IBS ou ISS nesta competência.' }}
      </p>
    </section>
    <section v-if="tab === 'sync'" class="panel">
      <section v-if="data.ibs_pending?.length">
        <h2>Arquivos IBS pendentes</h2>
        <p v-for="p in data.ibs_pending" :key="p.request_id">
          {{ p.request_id }} · {{ p.received }} de {{ p.total }} partes recebidas · {{ p.detail }}
        </p>
      </section>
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
      <div class="panel-heading">
        <h2>Consultas da empresa no ambiente</h2>
        <button v-if="can('system.companies', 'edit')" class="button outline" @click="open('ibs')">
          Habilitar integração IBS</button
        ><button v-if="can('system.companies', 'edit')" class="button outline" @click="configure">
          Configurar integração CBS
        </button>
      </div>
      <p class="report-note">
        O serviço da Receita define a janela incremental. A competência selecionada filtra a conferência
        local.
      </p>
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
      <p v-if="!data.jobs.length">Nenhuma consulta solicitada neste ambiente.</p>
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
.dfe-origin{display:block}
.rtc-controls,
.rtc .actions {
  display: flex;
  gap: 12px;
  align-items: end;
  flex-wrap: wrap;
}
.rtc-controls,
.rtc-metrics .panel {
  padding: 14px;
}
.rtc-controls label {
  min-width: 145px;
}
.rtc-metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(225px, 1fr));
  gap: 12px;
}
.rtc dl {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 6px 12px;
  margin: 10px 0 0;
}
.rtc dd {
  margin: 0;
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}
.rtc h2 {
  font-size: 1rem;
}
.rtc td {
  font-variant-numeric: tabular-nums;
}
.rtc .panel + .actions {
  margin-top: 10px;
}
</style>
