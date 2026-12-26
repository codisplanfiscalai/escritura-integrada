<script setup>
import { computed, ref, watch, onActivated, onDeactivated, onMounted, onUnmounted } from 'vue';
import BaseModal from './BaseModal.vue';
import Icon from './Icon.vue';
import ReceptionBookkeeping from './ReceptionBookkeeping.vue';
import DocumentPreview from './DocumentPreview.vue';
import NfeManifestation from './NfeManifestation.vue';
import CompanyCertificate from './CompanyCertificate.vue';
import { state, api, can, company, navigate, scope } from '../lib/workspace';
import { date, dateTime } from '../lib/format';
import { directions, receiptStates, receiptDiagnostic, services } from '../lib/reception.js';

const props = defineProps({ controller: { type: Object, required: true } });
const c = props.controller, m = c.m;
const service = m.provider === 'nfse_adn';
const title = services[m.provider].label;
const prefix = service ? 'adn' : 'dfe';
const documentType = service ? 'DANFSe' : 'DANFE';
const directionLabels = service ? {issued:'Prestadas',received:'Tomadas',both:'Prestadas e tomadas',unknown:'A conferir',intermediary:'Intermediação'} : directions;
const tabs = [
  ['documents','Documentos'], ['bookkeeping','Escrituração'],
  ['query','Consulta e certificado'], ['history','Histórico'],
];
const tab = ref('documents'), selection = ref([]), modal = ref(null);
const saving = ref(false), message = ref(''), observed = ref(false);
const rules = ref([]), rulesOpen = ref(false), clientEnabled = ref(false);
const serviceOptions = ref(null);
const canQuery = computed(() => can('fiscal.imports','import'));
const canManifest = computed(() => can('fiscal.imports','manifest'));
const canExport = computed(() => can('fiscal.imports','export'));
const canBook = computed(() => canQuery.value && canExport.value && can('fiscal.documents','book'));
const canConfigure = computed(() => canBook.value && can('fiscal.documents','create') && can('system.companies','edit'));
const events = computed(() => m.category === 'events');
const page = computed(() => new URLSearchParams(m.applied).get('category') === m.category ? m.data?.documents ?? [] : []);
const appliedCategory = computed(() => new URLSearchParams(m.applied).get('category') === m.category);
const displayedDirection = d => d.direction==='unknown' && d.company_roles?.includes('intermediary') ? 'Intermediação' : directionLabels[d.direction];
const eventLabels = {110111:'Cancelamento',110110:'Carta de correção',210200:'Confirmação da operação',
  210210:'Ciência da emissão',210220:'Desconhecimento da operação',210240:'Operação não realizada',
  101101:'Cancelamento',105102:'Cancelamento por substituição'};
function showCategory(category) {
  if (category === m.category) return;
  m.category = category;
  c.load();
}
function openLinkedDocument(row) {
  modal.value = {kind:'versions',row:{number:null,schema:'Documento vinculado'}};
  c.versions(row.linked_record_id);
}
const filter = computed(() => {
  const applied = new URLSearchParams(m.applied);
  return Object.fromEntries(['query','direction','competence'].map(key => [key, applied.get(key) || '']));
});
const environment = computed(() => services[m.provider].environments[m.environment]);
const automated = computed(() => m.data?.bookkeeping && (service ? m.data.bookkeeping.outgoing || m.data.bookkeeping.incoming : m.data.bookkeeping.enabled || m.data.bookkeeping.client_enabled));
const refreshNeeded = computed(() => page.value.some(d => d.automatic_posting?.status === 'pending'));
const status = r => receiptStates[r?.state] || 'Aguardando retorno';
const label = d => d.number ? (service ? 'NFS-e ' : 'NF-e ') + d.number : ({summary:'Resumo NF-e',event:'Evento'})[d.kind] || (d.document_type === 'EVENTO' ? 'Evento' : '') || d.schema || 'Documento';
const full = d => service ? d.document_type === 'NFSE' : d.kind === 'full_xml';
const bookable = d => full(d) && d.available && m.environment === 'production' && d.booking !== 'booked';
const stateOf = d => {
  if (d.versions_pending_review) return ['warning','Conferir versões'];
  if (d.booking === 'booked') return ['success','Escriturado'];
  if (d.kind === 'event' || d.document_type === 'EVENTO') return ['neutral','Evento'];
  if (d.kind === 'summary') return ['neutral','Pendente'];
  if (d.automatic_posting?.status === 'pending') return ['info','Na fila'];
  if (d.booking || d.automatic_posting?.status === 'review') return ['warning','Conferir'];
  return ['neutral',full(d) ? 'A escriturar' : 'Original arquivado'];
};

function select(d, checked) {
  selection.value = selection.value.filter(x => x.record_id !== d.record_id);
  if (checked) selection.value.push(d);
}
function selectPage(checked) {
  for (const d of page.value.filter(bookable)) select(d, checked);
}
function openDANFE(d) {
  const competence = d.booking_period || d.declared_competence?.slice(0,7);
  const reference = competence ? 'competência '+competence : d.issue_date ? 'emissão '+date(d.issue_date) : 'recibo '+d.reference_period;
  modal.value = { kind:'danfe', row:d, url:c.download(d).replace(/\/download$/, '/auxiliary'),
    subtitle:[company.value?.code,company.value?.name,reference].filter(Boolean).join(' · ') };
}
function openVersions(d) {
  modal.value = { kind:'versions', row:d };
  c.versions(d.record_id);
}
function openReceipt(key) {
  m.receipt = null; m.error = '';
  modal.value = { kind:'receipt', key };
  c.receipt(key);
}
async function openRegistered(d) {
  state.serviceDocument = {companyId:state.companyId,id:d.document_id,period:d.booking_period,direction:d.booking_direction,service};
  await navigate('documents');
}
async function openAssisted() {
  if (service) state.assistedServices = state.companyId;
  await navigate('assisted');
}
async function configureCompany() {
  await navigate('companies');
  if (state.tab === 'companies') state.receptionCompany = {companyId:state.companyId,uid:state.session?.user?.id};
}
function changeTarget() {
  modal.value = null;
  selection.value = []; m.intent = null; m.receipt = null; m.document = null;
  c.load();
}
function refresh() {
  if (tab.value === 'history') c.history(m.history?.offset || 0);
  else c.load(m.data?.offset || 0);
}
function activateTab(key) {
  tab.value = key;
  if (key === 'history' && !m.history) c.history();
}
function keyTab(event, index) {
  const keys = {ArrowRight:(index+1)%tabs.length,ArrowLeft:(index+tabs.length-1)%tabs.length,Home:0,End:tabs.length-1};
  const next = keys[event.key];
  if (next == null) return;
  event.preventDefault();
  event.currentTarget.parentElement.children[next].focus();
  activateTab(tabs[next][0]);
}
const nfstockEnabled = ref(false);
let context = 0, timer;
function configureRules() {
  rules.value = JSON.parse(JSON.stringify(m.data.bookkeeping.rules));
  clientEnabled.value = m.data.bookkeeping.client_enabled; nfstockEnabled.value=!!m.data.bookkeeping.nfstock_enabled;
  rulesOpen.value = true;
  message.value = '';
}
function configureServices() {
  serviceOptions.value = {...m.data.bookkeeping};
  message.value = '';
}
async function saveServices() {
  if (!serviceOptions.value || !canConfigure.value || saving.value) return;
  const token = context;
  saving.value = true; message.value = '';
  try {
    const result = await api(scope('/reception/nfse_adn/bookkeeping-settings'), {
      method:'PUT', body:{...serviceOptions.value},
    });
    if (token !== context) return;
    m.data.bookkeeping = result;
    serviceOptions.value = null;
    message.value = 'Automação salva para as próximas recepções.';
  } catch (error) {
    if (token === context) message.value = error.message;
  } finally {
    if (token === context) saving.value = false;
  }
}
function addRule() {
  rules.value.push({direction:'incoming',cfop:'',classification:'',treatment:{code:'',book_mode:'other_excluding_ipi',
    source:'',responsible:'',valid_from:state.period+'-01',valid_to:''}});
}
async function saveAutomation(enabled, selectedRules, client = m.data.bookkeeping.client_enabled, nfstock=m.data.bookkeeping.nfstock_enabled) {
  const current = m.data?.bookkeeping;
  if (!current || saving.value || !canConfigure.value) return;
  const token = context;
  saving.value = true; message.value = '';
  try {
    const result = await api(scope('/reception/nfe_distribution/bookkeeping-settings'), {
      method:'PUT', body:{enabled,version:current.version,rules:selectedRules,client_enabled:client,nfstock_enabled:!!nfstock},
    });
    if (token !== context) return;
    m.data.bookkeeping = result; rulesOpen.value = false;
    message.value = 'Configuração salva para os próximos recebimentos.';
  } catch (error) {
    if (token === context) message.value = error.message;
  } finally {
    if (token === context) saving.value = false;
  }
}
watch(() => [state.companyId,state.period,state.session?.user?.id,m.environment], () => {
  context++; serviceOptions.value = null; rulesOpen.value = false; selection.value = []; modal.value = null; message.value = ''; saving.value = false;
}, {flush:'sync'});
watch(() => state.companyId, () => { tab.value = 'documents'; });
watch(page, rows => {
  const booked = new Set(rows.filter(d => d.booking === 'booked').map(d => d.record_id));
  selection.value = selection.value.filter(d => !booked.has(d.record_id));
});
function start() {
  if (observed.value) return;
  observed.value = true;
  timer = setInterval(() => {
    const appliedQuery = new URLSearchParams(m.applied).get('query') || '';
    if (!document.hidden && tab.value==='documents' && refreshNeeded.value && !m.loading && !m.busy && !modal.value && m.query === appliedQuery) c.load(m.data.offset);
  },8000);
}
function stop() {
  observed.value = false; serviceOptions.value = null; rulesOpen.value = false; clearInterval(timer); context++; modal.value = null; saving.value = false;
}
onMounted(start); onActivated(start); onDeactivated(stop); onUnmounted(stop);
</script>

<template>
  <div class="view dfe-workspace">
    <header class="dfe-header">
      <div><h1>{{ title }}</h1><p>{{ company?.trade_name || company?.name }} · {{ service ? 'ADN · Serviços prestados e tomados' : 'NF-e modelo 55' }} · Recibos de {{ state.period.slice(0,4) }}</p></div>
      <div class="dfe-actions">
        <button class="button" :disabled="m.loading || m.busy || !c.readable()" @click="refresh"><Icon name="refresh"/> Atualizar</button>
        <button v-if="m.collecting" class="button" @click="c.stop()">Parar após o lote</button>
        <button v-else class="button primary" :disabled="m.busy || !canQuery || !m.data?.capabilities.remote_available" @click="c.collect()"><Icon name="download"/> {{ service ? 'Consultar lote NFS-e/ADN' : 'Consultar lote DF-e' }}</button>
      </div>
    </header>

    <p v-if="!c.readable()" class="message warning">Selecione uma empresa com permissão de leitura fiscal pelo F8.</p>
    <template v-else>
      <div class="dfe-status" aria-label="Situação da recepção">
        <strong>{{ environment }}</strong>
        <span v-if="m.data">NSU <code>{{ m.data.state.cursor }}</code></span>
        <span v-if="m.collecting || m.pages" role="status">{{ m.pages }} lote(s) · {{ m.downloaded }} recebido(s)</span>
        <span v-else-if="m.data?.state.next_allowed_at > Date.now()/1000">Próxima consulta {{ dateTime(m.data.state.next_allowed_at * 1000) }}</span>
        <button v-if="m.receipt && m.receipt.receipt_key" class="text-button" @click="openReceipt(m.receipt.receipt_key)">{{ status(m.receipt) }}</button>
        <span v-if="automated" class="dfe-badge success">Automação ativa</span>
      </div>
      <p v-if="m.error" class="message error" role="alert">{{ m.error }}</p>
      <div v-if="m.intent" class="message warning dfe-actions">
        Tentativa sem confirmação.
        <button class="button small" :disabled="m.busy" @click="c.receipt(m.intent.body.idempotency_key, true)">Conferir tentativa</button>
        <button class="button small" :disabled="m.busy" @click="c.capture(true)">Repetir mesma tentativa</button>
      </div>
      <div class="dfe-tabs" role="tablist" :aria-label="'Ferramentas '+title">
        <button v-for="([id,name],i) in tabs" :key="id" :id="prefix+'-tab-'+id" type="button" role="tab"
                :aria-selected="tab===id" :tabindex="tab===id ? 0 : -1" :aria-controls="prefix+'-'+id"
                @click="activateTab(id)" @keydown="keyTab($event,i)">{{ name }}</button>
      </div>

      <section v-show="tab==='documents'" class="panel dfe-browser" :id="prefix+'-documents'" role="tabpanel" :aria-labelledby="prefix+'-tab-documents'">
        <div class="dfe-actions dfe-categories" aria-label="Tipo de registro">
          <button type="button" class="button small" :class="{primary:!events}" :aria-pressed="!events" @click="showCategory('documents')">XMLs e resumos</button>
          <button type="button" class="button small" :class="{primary:events}" :aria-pressed="events" @click="showCategory('events')">Eventos</button>
          <span v-if="appliedCategory && m.data" role="status">{{ m.data.total }} registro(s)</span>
        </div>
        <form class="dfe-filters" @submit.prevent="c.load()">
          <label>Pesquisar<input type="search" v-model="m.query" maxlength="120" placeholder="Chave, número, NSU ou emitente"></label>
          <label v-if="!events">Direção<select v-model="m.direction" aria-label="Direção" @change="c.load()"><option value="">Todas</option><option v-for="(name,id) in directionLabels" :key="id" :value="id">{{ name }}</option></select></label>
          <label v-if="m.data?.targets?.length>1">Estabelecimento<select v-model="m.target" :disabled="m.busy || m.collecting" @change="changeTarget"><option value="">CNPJ principal</option><option v-for="t in m.data.targets" :key="t">{{ t }}</option></select></label>
          <label v-if="service && !events">Competência do XML<input type="month" v-model="m.competence" @change="c.load()"></label>
          <button class="button" :disabled="m.loading">Buscar</button>
          <button v-if="selection.length" type="button" class="button primary" @click="activateTab('bookkeeping')">Conferir seleção ({{ selection.length }})</button>
        </form>
        <div class="table-scroll dfe-grid" tabindex="0" :aria-label="(events?'Eventos ':'Documentos ')+title" :aria-busy="m.loading">
          <table v-if="events">
            <thead><tr><th scope="col">Evento / NSU</th><th scope="col">Chave do documento</th><th scope="col">Recebido em</th><th scope="col">Vínculo</th><th scope="col">Ações</th></tr></thead>
            <tbody>
              <tr v-for="d in page" :key="d.record_id">
                <td><strong>{{ eventLabels[d.event_code || d.event_type] || 'Evento fiscal' }}</strong><small class="mono">{{ d.nsu }}<template v-if="d.event_code || d.event_type"> · {{ d.event_code || d.event_type }}</template></small></td>
                <td class="mono wrap-anywhere">{{ d.event_document_key || 'Indisponível no XML' }}</td>
                <td>{{ dateTime(d.received_at) }}</td>
                <td><button v-if="d.linked_record_id" class="button small" @click="openLinkedDocument(d)">Documento vinculado</button><span v-else>Sem vínculo neste exercício</span></td>
                <td><div class="dfe-row-actions"><a v-if="d.available && canExport" :href="c.download(d)" class="button small">XML</a><button class="button small" @click="openReceipt(d.receipt_key)">Recibo</button></div></td>
              </tr>
              <tr v-if="!page.length"><td colspan="5">{{ m.loading ? 'Carregando eventos…' : 'Nenhum evento para estes filtros.' }}</td></tr>
            </tbody>
          </table>
          <table v-else>
            <thead><tr>
              <th v-if="canBook"><input type="checkbox" aria-label="Selecionar XMLs da página" :disabled="!page.some(bookable)" :checked="page.some(bookable) && page.filter(bookable).every(d=>selection.some(x=>x.record_id===d.record_id))" @change="selectPage($event.target.checked)"></th>
              <th scope="col">Documento</th><th scope="col">Emitente</th><th scope="col">Emissão</th><th scope="col">Direção</th>
              <th v-if="service" scope="col">Competência</th><th scope="col">Disponibilidade</th><th scope="col">Escrituração</th><th scope="col">Ações</th>
            </tr></thead>
            <tbody>
              <tr v-for="d in page" :key="d.record_id">
                <td v-if="canBook"><input type="checkbox" :disabled="!bookable(d)" :checked="selection.some(x=>x.record_id===d.record_id)" :aria-label="'Selecionar '+label(d)" @change="select(d,$event.target.checked)"></td>
                <td><strong>{{ label(d) }}</strong><small class="mono" :title="d.xml_access_key || d.access_key">{{ d.nsu }}</small></td>
                <td class="dfe-issuer" :title="d.issuer_name">{{ d.issuer_name || '—' }}<small v-if="d.issuer_tax_id">{{ d.issuer_tax_id }}</small></td>
                <td>{{ d.issue_date ? d.issue_date.slice(0,10).split('-').reverse().join('/') : '—' }}</td>
                <td>{{ displayedDirection(d) }}</td>
                <td v-if="service">{{ d.declared_competence?.slice(0,7) || '—' }}</td>
                <td>{{ full(d) && d.available ? 'XML completo' : d.kind==='summary' ? 'Resumo' : 'Indisponível' }}</td>
                <td><span class="dfe-badge" :class="stateOf(d)[0]" :title="d.automatic_posting?.reason">{{ stateOf(d)[1] }}</span><small v-if="d.booking_period">{{ d.booking_period }}</small></td>
                <td><div class="dfe-row-actions">
                  <button v-if="d.document_id" class="button small" @click="openRegistered(d)">Registro</button>
                  <button v-if="bookable(d) && canBook && !d.document_id" class="button small" @click="modal={kind:'review',row:d}">Conferir</button>
                  <button v-if="full(d) && d.available && canExport" class="button small" @click="openDANFE(d)">{{ documentType }}</button>
                  <a v-if="d.available && canExport" :href="c.download(d)" class="button small" title="Baixar XML original">XML</a>
                  <button v-if="!service && canManifest && d.available && (d.kind==='summary' || d.direction==='received')"
                    class="button small" @click="modal={kind:'manifestation',row:d}">Manifestação</button>
                  <button class="button small" @click="openVersions(d)">Versões<span v-if="d.version_count>1"> ({{ d.version_count }})</span></button>
                  <button class="button small" :disabled="m.busy" @click="openReceipt(d.receipt_key)">Recibo</button>
                </div></td>
              </tr>
              <tr v-if="!page.length"><td :colspan="(canBook ? 8 : 7)+(service ? 1 : 0)">{{ m.loading ? 'Carregando acervo…' : 'Nenhum documento para estes filtros.' }}</td></tr>
            </tbody>
          </table>
        </div>
        <footer class="dfe-footer">
          <div class="dfe-actions">
            <button class="button small" :disabled="m.loading || !m.data?.offset" @click="c.load(Math.max(0,m.data.offset-20))">Anterior</button>
            <span>Página {{ Math.floor((m.data?.offset || 0)/20)+1 }}</span>
            <button class="button small" :disabled="m.loading || !m.data?.has_more" @click="c.load(m.data.offset+20)">Próxima</button>
          </div>
          <a v-if="canExport && m.data && appliedCategory" class="button small" :href="c.report()">Exportar acervo CSV</a>
        </footer>
      </section>

      <section v-show="tab==='bookkeeping'" :id="prefix+'-bookkeeping'" role="tabpanel" :aria-labelledby="prefix+'-tab-bookkeeping'">
        <div class="panel dfe-pane">
          <div class="dfe-section-title">
            <div><h2>Escrituração automática</h2><p>{{ automated ? 'Ativa nesta empresa' : 'Desativada nesta empresa' }}</p></div>
            <button v-if="service && canConfigure && m.data?.bookkeeping" class="button primary" @click="configureServices">Configurar automação</button>
            <div v-if="!service && canConfigure && m.data?.bookkeeping" class="dfe-actions">
              <button class="button" @click="configureRules">Regras fiscais ({{ m.data.bookkeeping.rules.length }})</button>
              <button class="button" :class="{primary:!m.data.bookkeeping.enabled}" :disabled="saving"
                @click="m.data.bookkeeping.rules.length ? saveAutomation(!m.data.bookkeeping.enabled,m.data.bookkeeping.rules) : configureRules()"
                >{{ m.data.bookkeeping.enabled ? 'Desativar no DF-e' : 'Ativar no DF-e' }}</button>
            </div>
          </div>
          <p v-if="service">Usa a competência declarada no XML e o perfil vigente de serviços. Notas com retenções sem valores exigidos, eventos ou versões divergentes ficam para conferência.</p>
          <p v-else>Aplica as regras fiscais da empresa às NF-e em produção. A entrada usa a data de movimentação declarada. Data ausente, CFOP ou tributos pendentes, cancelamentos e versões divergentes ficam para conferência.</p>
          <p v-if="message" role="status">{{ message }}</p>
          <div class="dfe-actions">
            <template v-if="!service && m.data?.bookkeeping">
              <span class="dfe-badge" :class="{success:m.data.bookkeeping.enabled}">DF-e: {{ m.data.bookkeeping.enabled ? 'ativa' : 'desativada' }}</span>
              <span class="dfe-badge" :class="{success:m.data.bookkeeping.client_enabled}">Integração do cliente: {{ m.data.bookkeeping.client_enabled ? 'ativa' : 'desativada' }}</span>
              <span>O botão desta tela altera apenas o DF-e. Para alterar a integração do cliente, use Regras fiscais.</span>
            </template>
            <span v-else-if="m.data?.bookkeeping?.client_enabled" class="dfe-badge success">Integração do cliente ativa</span>
            <button v-if="service && can('fiscal.documents','read')" class="button" @click="state.fiscalOperation='provided';navigate('documents')">Livros de serviços</button>
            <button v-else-if="!service && can('fiscal.masters','read')" class="button" @click="navigate('cfop')">CFOP e associações</button>
            <button v-if="can('fiscal.assessments','read')" class="button" @click="openAssisted">Abrir apuração assistida</button>
            <button v-if="selection.length" class="button" @click="selection=[]">Limpar seleção</button>
          </div>
        </div>
        <ReceptionBookkeeping v-if="m.configuration" :target="m.target" :provider="m.provider" :environment="m.environment" :filters="filter" :selected="selection"/>
      </section>

      <section v-show="tab==='query'" class="panel dfe-pane" :id="prefix+'-query'" role="tabpanel" :aria-labelledby="prefix+'-tab-query'">
        <h2>{{ service ? 'Conexão com o ADN' : 'Conexão com a SEFAZ' }}</h2>
        <p>Consulta por NSU em {{ environment }}, com o certificado A1 do cadastro. As datas da consulta identificam o recibo.</p>
        <div class="dfe-actions">
          <button class="button" :disabled="m.busy || !m.configuration || !canQuery" @click="c.check">Conferir A1 local</button>
          <button v-if="can('system.companies','edit')" class="button" :disabled="m.busy" @click="configureCompany">Configurar empresa</button>
        </div>
        <p v-if="m.check" class="message" :class="m.check.ready ? 'success' : 'warning'" role="status">{{ m.check.message }}</p>
        <p v-if="m.data && !m.data.capabilities.remote_available" class="message warning">{{ m.data.capabilities.coverage }}</p>
        <CompanyCertificate v-if="tab==='query' && can('system.companies','read')" :company-id="state.companyId"/>
        <p v-if="!service">Coordene os intervalos e o NSU com outros sistemas que consultam o mesmo CNPJ. Para NF-e emitidas pela própria empresa, use os XMLs do emissor em Importações fiscais.</p>
      </section>

      <section v-show="tab==='history'" class="panel dfe-browser" :id="prefix+'-history'" role="tabpanel" :aria-labelledby="prefix+'-tab-history'">
        <div class="dfe-section-title dfe-pane">
          <h2>Histórico de consultas</h2><a v-if="canExport && m.data" class="button small" :href="c.report('occurrences')">Exportar recepções CSV</a>
        </div>
        <div class="table-scroll dfe-grid" tabindex="0" :aria-label="'Histórico '+title">
          <table><thead><tr><th>Recebido em</th><th>Referência</th><th>Situação</th><th>Documentos</th><th>Ações</th></tr></thead>
            <tbody><tr v-for="r in (m.history?.receipts || m.data?.receipts || [])" :key="r.receipt_key">
              <td>{{ dateTime(r.created_at) }}</td><td>{{ r.period }}</td><td>{{ status(r) }}</td><td>{{ r.count }}</td><td><button class="button small" :disabled="m.busy" @click="openReceipt(r.receipt_key)">Abrir recibo</button></td>
            </tr><tr v-if="!(m.history?.receipts || m.data?.receipts || []).length"><td colspan="5">{{ m.historyLoading ? 'Carregando recibos…' : 'Nenhuma consulta nesta página.' }}</td></tr></tbody>
          </table>
        </div>
        <footer class="dfe-footer"><div class="dfe-actions">
          <button class="button small" :disabled="m.historyLoading || !m.history?.offset" @click="c.history(m.history.offset-20)">Anterior</button>
          <span>Página {{ Math.floor((m.history?.offset || 0)/20)+1 }}</span>
          <button class="button small" :disabled="m.historyLoading || !m.history?.has_more" @click="c.history(m.history.offset+20)">Próxima</button>
        </div></footer>
      </section>
    </template>

    <BaseModal v-if="serviceOptions" title="Automação da escrituração de serviços" @close="serviceOptions=null">
      <form id="adn-posting-settings" @submit.prevent="saveServices">
        <div class="service-options">
          <label><input type="checkbox" v-model="serviceOptions.outgoing"> Escriturar serviços prestados</label>
          <label><input type="checkbox" v-model="serviceOptions.incoming"> Escriturar serviços tomados</label>
          <label><input type="checkbox" v-model="serviceOptions.nfstock_enabled"> Incluir NFS-e recebidas do NF-Stock</label>
          <label><input type="checkbox" v-model="serviceOptions.client_enabled"> Incluir XMLs nacionais da integração do cliente</label>
        </div>
        <p>As opções se aplicam a novos recebimentos em produção. O perfil fiscal vigente determina a base, o ISS declarado e o ISS retido escriturados em cada livro.</p>
        <p v-if="message" class="message warning" role="alert">{{ message }}</p>
      </form>
      <template #footer><button class="button" @click="serviceOptions=null">Cancelar</button>
        <button form="adn-posting-settings" type="submit" class="button primary" :disabled="saving">Salvar automação</button></template>
    </BaseModal>
    <BaseModal v-if="rulesOpen" title="Regras fiscais da escrituração DF-e" wide @close="rulesOpen=false">
      <form id="dfe-rules" @submit.prevent="saveAutomation(m.data.bookkeeping.enabled,rules,clientEnabled,nfstockEnabled)">
        <label class="inline-check"><input type="checkbox" v-model="nfstockEnabled"> Incluir notas elegíveis recebidas do NF-Stock</label>
        <label class="inline-check"><input type="checkbox" v-model="clientEnabled"> Escriturar também as NF-e recebidas pela integração do cliente</label>
        <p class="field-help">Configure por sentido, CFOP de escrituração e CST/CSOSN. Aplique a regra de Outras, excluído o IPI, apenas às operações que têm esse tratamento validado.</p>
        <fieldset v-for="(rule,index) in rules" :key="index" class="dfe-rule" :disabled="saving">
          <legend>Regra {{ index+1 }}</legend>
          <label>Sentido<select v-model="rule.direction"><option value="incoming">Entrada</option><option value="outgoing">Saída</option></select></label>
          <label>CFOP de escrituração<input v-model.trim="rule.cfop" required inputmode="numeric" pattern="[123567][0-9]{3}" maxlength="4"></label>
          <label>CST ou CSOSN<input v-model.trim="rule.classification" required inputmode="numeric" pattern="[0-9]{2,3}" maxlength="3"></label>
          <label>Vigência inicial<input type="date" v-model="rule.treatment.valid_from" required></label>
          <label>Vigência final<input type="date" v-model="rule.treatment.valid_to"></label>
          <label>Identificação<input v-model.trim="rule.treatment.code" required maxlength="100"></label>
          <label>Fundamento<input v-model.trim="rule.treatment.source" required maxlength="1000"></label>
          <label>Responsável<input v-model.trim="rule.treatment.responsible" required maxlength="200"></label>
          <button type="button" class="button small" @click="rules.splice(index,1)">Remover regra</button>
        </fieldset>
        <button type="button" class="button small" :disabled="rules.length>=50 || saving" @click="addRule">Adicionar regra</button>
        <p v-if="message" class="message warning" role="alert">{{ message }}</p>
      </form>
      <template #footer><button class="button" @click="rulesOpen=false">Cancelar</button>
        <button form="dfe-rules" type="submit" class="button primary" :disabled="saving">Salvar regras</button></template>
    </BaseModal>
    <DocumentPreview v-if="modal?.kind==='danfe'" :url="modal.url" :title="documentType+' · '+label(modal.row)"
      :model="service ? 'NFSE' : '55'" :subtitle="modal.subtitle"
      @close="modal=null"/>
    <NfeManifestation v-if="modal?.kind==='manifestation'" :row="modal.row" :company-id="state.companyId" @close="modal=null"/>
    <BaseModal v-if="modal?.kind==='review'" :title="'Conferir · '+label(modal.row)" wide @close="modal=null">
      <p v-if="modal.row.automatic_posting?.reason" class="message warning">{{ modal.row.automatic_posting.reason }}</p>
      <p v-if="modal.row.versions_pending_review" class="message warning">Compare os originais na guia Versões antes de confirmar a escrituração.</p>
      <ReceptionBookkeeping :target="m.target" :provider="m.provider" :environment="m.environment" :filters="filter" :selected="[modal.row]" single/>
    </BaseModal>
    <BaseModal v-if="modal?.kind==='versions'" :title="'Versões e origens · '+label(modal.row)" wide @close="modal=null">
      <p v-if="m.documentLoading" role="status">Carregando versões…</p>
      <p v-else-if="!m.document">{{ m.error || 'Versões indisponíveis.' }}</p>
      <template v-if="m.document">
        <p>{{ m.document.version_count }} versão(ões) · {{ m.document.occurrence_count }} recepção(ões).</p>
        <p v-if="m.document.versions_pending_review" class="message warning">Os originais têm hashes distintos e exigem conferência.</p>
        <div class="table-scroll"><table><thead><tr><th>Hash SHA-256</th><th>Última recepção</th><th>NSU</th><th>Ações</th></tr></thead>
          <tbody><tr v-for="v in m.document.versions" :key="v.receipt_key+':'+v.nsu">
            <td class="mono wrap-anywhere">{{ v.sha256 || 'Indisponível' }}</td><td>{{ dateTime(v.last_received_at) }}</td><td>{{ v.nsu }}</td>
            <td><div class="dfe-row-actions"><a v-if="canExport && v.available" class="button small" :href="c.download(v)">XML</a><button class="button small" @click="openReceipt(v.receipt_key)">Recibo</button></div></td>
          </tr></tbody></table></div>
        <div class="dfe-actions"><button class="button small" :disabled="m.documentLoading || !m.document.offset" @click="c.versions(m.document.record_id,m.document.offset-20)">Anteriores</button>
          <button class="button small" :disabled="m.documentLoading || !m.document.has_more" @click="c.versions(m.document.record_id,m.document.offset+20)">Mais versões</button></div>
      </template>
    </BaseModal>
    <BaseModal v-if="modal?.kind==='receipt'" title="Log da recepção" @close="modal=null">
      <template v-if="m.receipt && m.receipt.receipt_key===modal.key">
        <h3>{{ status(m.receipt) }}</h3><p>{{ receiptDiagnostic(m.receipt) }}</p>
        <p>NSU anterior <code>{{ m.receipt.cursor_before }}</code> · NSU confirmado <code>{{ m.receipt.cursor_after || m.receipt.cursor_before }}</code></p>
        <p v-if="m.receipt.missing_documents_review" class="message warning">Rejeição 656. Confira a lacuna e os arquivos antes de ajustar o cursor.</p>
        <p v-if="m.receipt.error_codes?.length">Códigos {{ m.receipt.error_codes.join(', ') }}</p>
        <a v-if="m.receipt.file_id && canExport" class="button" :href="c.download(m.receipt,true)">Baixar retorno original</a>
      </template>
      <p v-else role="status">{{ m.error || 'Consultando recibo…' }}</p>
    </BaseModal>
  </div>
</template>

<style scoped>
.dfe-workspace{display:flex;flex-direction:column;height:100%;min-height:320px;gap:10px}
.dfe-header,.dfe-status,.dfe-actions,.dfe-section-title,.dfe-footer{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.dfe-header,.dfe-section-title,.dfe-footer{justify-content:space-between}
.dfe-header h1,.dfe-section-title h2,.dfe-pane h2{margin:0}
.dfe-header p,.dfe-pane p{font-size:12px;color:var(--muted);margin:4px 0 0}
.dfe-status{padding:0 2px;gap:14px;min-height:24px;font-size:12px;color:var(--muted)}
.dfe-status strong,.dfe-status code{color:var(--ink,#153547)}
.dfe-status .dfe-badge{margin-left:auto}
.dfe-tabs{display:flex;border-bottom:1px solid var(--line);gap:4px;overflow-x:auto;flex-shrink:0}
.dfe-tabs button{padding:9px 13px;border:none;background:transparent;color:var(--muted);white-space:nowrap;border-bottom:2px solid transparent}
.dfe-tabs button[aria-selected=true]{border-bottom-color:#18677a;color:#174556;font-weight:700}
.dfe-categories{padding:10px 12px 0}
.dfe-browser{display:flex;flex-direction:column;flex:1;min-height:0;overflow:hidden}
.dfe-filters{display:flex;align-items:end;gap:10px;flex-wrap:wrap;padding:10px 14px}
.dfe-filters label:first-child{flex:1;min-width:210px;max-width:430px}
.dfe-filters label{margin:0;font-size:11px;min-width:120px}
.dfe-filters input,.dfe-filters select{margin-top:3px}
.dfe-grid{flex:1;min-height:90px;overflow:auto;border-block:1px solid var(--line)}
.dfe-grid th{position:sticky;top:0;z-index:1;background:#f3f7f9;white-space:nowrap}
.dfe-grid td,.dfe-grid th{padding:7px 11px;vertical-align:middle}
.dfe-grid small{display:block;color:var(--muted);margin-top:2px}
.dfe-grid input[type=checkbox]{width:auto;margin:0}
.dfe-issuer{max-width:240px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dfe-row-actions{display:flex;align-items:center;gap:4px;white-space:nowrap}
.dfe-row-actions .button{padding-inline:7px}
.dfe-badge{display:inline-block;padding:3px 7px;border-radius:5px;font-size:11px;white-space:nowrap;background:#edf1f4;color:#455765}
.dfe-badge.success{background:#e6f4eb;color:#1a6346}.dfe-badge.warning{background:#fff1d6;color:#754d0c}.dfe-badge.info{background:#e4f0f8;color:#215974}
.dfe-footer{padding:8px 14px;font-size:12px}
.dfe-pane{padding:14px}
.dfe-pane .dfe-actions{margin-top:10px}
.service-options{display:grid;gap:9px}.service-options label{display:flex;align-items:center;gap:8px}.service-options input{width:auto}
.dfe-rule{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));align-items:end;gap:8px;border:1px solid var(--line);margin:8px 0;padding:10px}
@media (max-height:690px){.dfe-workspace{min-height:390px}}
@media (max-width:760px){.dfe-header,.dfe-filters{gap:6px}.dfe-grid td,.dfe-grid th{padding:6px 8px}.dfe-filters label:first-child{max-width:none}}
</style>
