<script setup>
import { computed, ref, watch } from 'vue';
import BaseModal from '../components/BaseModal.vue';
import SectionTabs from '../components/SectionTabs.vue';
import ReportPdfPreview from '../components/ReportPdfPreview.vue';
import TableView from '../components/ProductAnalysisTable.vue';
import Picker from '../components/ProductAnalysisPicker.vue';
import Controls from '../components/ProductAnalysisControls.vue';
import ExportQueue from '../components/ProductAnalysisExports.vue';
import Projection from '../components/ProductAnalysisProjection.vue';
import {
  state,
  company,
  api,
  scope,
  useResource,
  can,
  captureContext,
  contextMatches,
  saveDownload,
  notify,
} from '../lib/workspace';
import { query, sections, models, renderValue, routine } from '../lib/product-analysis';
import { dateTime } from '../lib/format';

const tab = ref('dashboard'),
  report = ref('summary'),
  selectedScenario = ref(''),
  rule = ref(''),
  item = ref(null),
  detail = ref(null),
  pdf = ref(''),
  downloadError = ref('');
const page = ref(1),
  relatedPage = ref(1),
  size = 50;
const initial = () => ({
  start: state.period,
  end: state.period,
  cut: '',
  order: 'product',
  criterion: 'sales',
  limits: '70,90,97',
  class: '',
  side: '',
});
const draft = ref(initial()),
  products = ref([]),
  suppliers = ref([]),
  stores = ref([]),
  filters = ref({ ...initial(), products: [], suppliers: [] });
const selection = computed(() => ({
  ...draft.value,
  products: products.value.map((x) => x.id),
  suppliers: suppliers.value.map((x) => x.id),
  store: stores.value[0]?.id || '',
}));
const filterError = ref('');
function apply() {
  if (!draft.value.start || !draft.value.end || draft.value.start > draft.value.end) {
    filterError.value = 'Confira a competência inicial e a final.';
    return;
  }
  filterError.value = '';
  filters.value = { ...selection.value };
  pdf.value = '';
  page.value = 1;
  relatedPage.value = 1;
}
function annual() {
  const y = (draft.value.start || state.period).slice(0, 4);
  draft.value.start = y + '-01';
  draft.value.end = y + '-12';
  draft.value.cut = '';
  apply();
}
watch(
  () => [state.companyId, state.period],
  () => {
    draft.value = initial();
    products.value = [];
    suppliers.value = [];
    stores.value = [];
    selectedScenario.value = '';
    rule.value = '';
    detail.value = null;
    item.value = null;
    downloadError.value = '';
    apply();
  },
);
watch([tab, report, selectedScenario], () => {
  page.value = 1;
  relatedPage.value = 1;
  pdf.value = '';
  downloadError.value = '';
});
const model = computed(() => (tab.value === 'reports' ? report.value : tab.value));
const path = (tail = '') => scope('/product-analysis' + tail);
const { data, loading, error, reload } = useResource(
  async () => {
    if (!state.companyId) return {};
    if (tab.value === 'projection' || model.value === 'projection') {
      const saved = await api(path('/scenarios'));
      const snapshot = selectedScenario.value
        ? await api(path('/scenarios/' + selectedScenario.value))
        : null;
      return {
        saved,
        snapshot,
        columns: {
          component: 'Componente',
          keep_cents: 'Manter total ao cliente',
          preserve_cents: 'Preservar margem',
        },
      };
    }
    return api(
      path(
        '?' +
          query({
            ...filters.value,
            model: model.value,
            related: tab.value === 'purchases' ? '1' : '0',
            page: page.value,
            size,
            related_page: relatedPage.value,
          }),
      ),
    );
  },
  {},
  () => [tab.value, report.value, selectedScenario.value, filters.value, page.value, relatedPage.value],
);
const queue = ref(null),
  background = ref(false);
const reportQuery = computed(() => query({ ...filters.value, scenario: selectedScenario.value }));
async function download(format) {
  if (background.value || (data.value.count || 0) > 500) {
    await queue.value?.enqueue(report.value, format, { ...filters.value, scenario: selectedScenario.value });
    return;
  }
  const filename = report.value + '-' + filters.value.start + '-' + filters.value.end + '.xlsx';
  const url = path('/reports/' + report.value + '/' + format + '?' + reportQuery.value);
  if (format === 'pdf') {
    pdf.value = '/api' + url;
    return;
  }
  const ctx = captureContext();
  try {
    const blob = await api(url, { responseType: 'blob' });
    if (contextMatches(ctx)) saveDownload(blob, filename);
  } catch (e) {
    if (contextMatches(ctx)) downloadError.value = e.message;
  }
}
function savedScenario(id) {
  selectedScenario.value = id;
  report.value = 'projection';
  tab.value = 'reports';
  notify('Cenário salvo.');
}
function drill(row) {
  products.value = [{ id: row.sku, name: row.name }];
  if (row._supplier) {
    suppliers.value = [{ id: row._supplier, name: row.supplier }];
    draft.value.side = 'entry';
  } else {
    draft.value.side = '';
  }
  apply();
  report.value = 'movements';
  tab.value = 'reports';
}
function edit(k, e = null) {
  rule.value = k;
  item.value = e;
}
function saved() {
  rule.value = '';
  detail.value = null;
  item.value = null;
  reload();
  notify('Controle salvo.');
}
const assisted = ref(null),
  assistError = ref(''),
  assistBusy = ref(false);
function openDetail(row) {
  detail.value = row;
  assisted.value = null;
  assistError.value = '';
  assistBusy.value = false;
}
async function readAssisted() {
  const ctx = captureContext(),
    r = detail.value;
  assistBusy.value = true;
  assistError.value = '';
  try {
    const d = await api(path('/documents/' + r._doc + '/assisted'));
    if (contextMatches(ctx) && r === detail.value) assisted.value = d;
  } catch (e) {
    if (contextMatches(ctx) && r === detail.value) assistError.value = e.message;
  } finally {
    if (contextMatches(ctx) && r === detail.value) assistBusy.value = false;
  }
}
</script>
<template>
  <section class="page pa">
    <header class="page-heading">
      <div>
        <h1>Produtos e margens</h1>
        <p>{{ company?.trade_name || company?.name }}</p>
      </div>
      <button v-if="can(routine, 'edit')" class="button" @click="edit('opening')">
        Controles da análise
      </button>
    </header>
    <form class="panel filters" @submit.prevent="apply">
      <div class="form-grid">
        <label>Competência inicial<input type="month" v-model="draft.start" required /></label
        ><label>Competência final<input type="month" v-model="draft.end" required /></label>
        <label
          >Inventário em<input
            type="date"
            v-model="draft.cut"
            title="Em branco utiliza o último dia do período"
        /></label>
        <Picker kind="stores" v-model="stores" label="Estabelecimento" :filters="draft" single /><Picker
          kind="products"
          v-model="products"
          label="Produtos"
          :filters="selection"
        /><Picker kind="suppliers" v-model="suppliers" label="Fornecedores" :filters="selection" />
        <label
          >Agrupar compras por<select v-model="draft.order">
            <option value="product">Produto → fornecedor</option>
            <option value="supplier">Fornecedor → produto</option>
          </select></label
        >
        <label v-if="model === 'movements'"
          >Movimentos<select v-model="draft.side">
            <option value="">Todos</option>
            <option value="entry">Compras e devoluções de compra</option>
            <option value="sale">Vendas e devoluções de venda</option>
          </select></label
        ><template v-if="model === 'abcd'"
          ><label
            >Critério da curva<select v-model="draft.criterion">
              <option value="sales">Faturamento após devoluções</option>
              <option value="margin">Margem de contribuição</option>
              <option value="quantity">Quantidade vendida</option>
            </select></label
          ><label>Limites acumulados A, B e C (%)<input v-model="draft.limits" required /></label
          ><label
            >Classe<select v-model="draft.class">
              <option value="">Todas</option>
              <option v-for="c in ['A', 'B', 'C', 'D']" :key="c">{{ c }}</option>
            </select></label
          ></template
        >
      </div>
      <div class="actions">
        <button type="button" class="button" @click="annual">Ano inteiro</button
        ><button class="button primary">Aplicar filtros</button>
      </div>
      <p v-if="filterError" class="message error">{{ filterError }}</p>
    </form>
    <SectionTabs v-model="tab" id="products" label="Análise de produtos" :tabs="sections" />
    <section role="tabpanel" :id="'products-panel-' + tab" :aria-labelledby="'products-tab-' + tab">
      <div v-if="tab === 'reports'" class="panel toolbar">
        <label
          >Modelo de relatório<select v-model="report">
            <option v-for="(label, k) in models" :key="k" :value="k">{{ label }}</option>
          </select></label
        >
        <label
          ><input type="checkbox" v-model="background" v-if="!(data.count > 500)" /><span>{{
            data.count > 500 ? 'Geração em segundo plano pelo volume do recorte' : 'Gerar em segundo plano'
          }}</span></label
        >
        <button
          v-if="can(routine, 'print')"
          class="button"
          :disabled="loading || !!error || (report === 'projection' && !selectedScenario)"
          @click="download('pdf')"
        >
          {{ background || data.count > 500 ? 'Gerar PDF' : 'Visualizar PDF' }}
        </button>
        <button
          v-if="can(routine, 'export')"
          class="button"
          :disabled="loading || !!error || (report === 'projection' && !selectedScenario)"
          @click="download('xlsx')"
        >
          Exportar Excel
        </button>
      </div>
      <ExportQueue v-if="tab === 'reports'" ref="queue" @preview="pdf = $event" />
      <p v-if="downloadError" class="message error">{{ downloadError }}</p>
      <ReportPdfPreview v-if="pdf" :url="pdf" :title="models[report]" @close="pdf = ''" />
      <p v-if="loading" role="status">Consultando a escrituração…</p>
      <div v-if="error" role="alert" class="message error">
        {{ error }} <button class="text-button" @click="reload">Tentar novamente</button>
      </div>
      <Projection
        v-if="tab === 'projection'"
        :filters="filters"
        :labels="data.columns"
        @saved="savedScenario"
      />
      <div v-if="tab === 'projection' || model === 'projection'" class="panel filters">
        <label
          >Cenários salvos<select v-model="selectedScenario">
            <option value="">Selecione</option>
            <option v-for="s in data.saved || []" :key="s.id" :value="s.id">
              {{ s.name }} · {{ dateTime(s.date) }}
            </option>
          </select></label
        >
        <template v-if="data.snapshot"
          ><p>{{ data.snapshot.note }}</p>
          <TableView :labels="data.columns" :rows="data.snapshot.rows"
        /></template>
      </div>
      <template v-else-if="data.rows && !error">
        <div v-if="tab === 'dashboard'" class="metrics">
          <article v-for="(v, k) in data.summary" :key="k" class="panel">
            <small>{{ data.columns[k] }}</small
            ><strong>{{ renderValue(k, v) }}</strong>
          </article>
        </div>
        <details v-if="data.pending_count" class="panel filters">
          <summary>{{ data.pending_count }} pendência(s) na escrituração do recorte</summary>
          <TableView :rows="data.pending" :labels="data.columns" :columns="['date', 'document', 'reason']" />
          <p v-if="data.pending_count > data.pending.length">
            Exibindo as primeiras {{ data.pending.length }} ocorrências.
          </p>
        </details>
        <article class="panel grid">
          <header>
            <h3>{{ tab === 'dashboard' ? 'Análise por produto' : models[model] }}</h3>
            <small>{{ data.scope }}</small>
          </header>
          <TableView
            :rows="data.rows"
            :labels="data.columns"
            :action="
              model === 'movements'
                ? 'Ver item'
                : tab === 'dashboard'
                  ? 'Movimentações'
                  : tab === 'purchases'
                    ? 'Ver entradas'
                    : ''
            "
            @open="model === 'movements' ? openDetail($event) : drill($event)"
          />
          <footer class="actions">
            <span>{{ data.count }} registro(s) · Página {{ page }}</span
            ><button class="button small" :disabled="page === 1" @click="page--">Anterior</button
            ><button class="button small" :disabled="page * size >= data.count" @click="page++">
              Próxima
            </button>
          </footer>
        </article>
        <article v-if="data.related && tab === 'purchases'" class="panel grid">
          <header>
            <h3>Vendas dos mesmos produtos no período</h3>
            <small
              >Cada venda entra uma vez por produto. A atribuição a um fornecedor exige rastreabilidade de
              origem.</small
            >
          </header>
          <TableView
            :rows="data.related.rows"
            :labels="data.columns"
            action="Ver vendas"
            @open="
              drill($event);
              draft.side = 'sale';
              apply();
            "
          />
          <footer class="actions">
            <span>{{ data.related.count }} produto(s) · Página {{ relatedPage }}</span
            ><button class="button small" :disabled="relatedPage === 1" @click="relatedPage--">
              Anterior</button
            ><button
              class="button small"
              :disabled="relatedPage * size >= data.related.count"
              @click="relatedPage++"
            >
              Próxima
            </button>
          </footer>
        </article>
        <article v-if="data.monthly" class="panel grid">
          <header><h3>Evolução por competência</h3></header>
          <TableView :rows="data.monthly" :labels="data.columns" />
        </article>
      </template>
    </section>
    <BaseModal v-if="detail && !rule" title="Item da escrituração" wide @close="detail = null"
      ><dl>
        <template
          v-for="k in [
            'name',
            'date',
            'document',
            'series',
            'item',
            'cfop',
            'event',
            'quantity',
            'unit',
            'amount_cents',
            'source',
            'calculation',
          ]"
          :key="k"
          ><dt>{{ data.columns?.[k] || k }}</dt>
          <dd>{{ renderValue(k, detail[k]) }}</dd></template
        >
      </dl>
      <p v-if="detail._key">Chave {{ detail._key }}</p>
      <button
        v-if="!detail._control && can('fiscal.assessments')"
        class="button"
        :disabled="assistBusy"
        @click="readAssisted"
      >
        Consultar histórico da apuração assistida CBS
      </button>
      <p v-if="assistError" class="message error">{{ assistError }}</p>
      <div v-if="assisted">
        <p>{{ assisted.note }}</p>
        <p v-if="!assisted.rows.length">
          Nenhum retorno oficial disponível para esta chave no ambiente consultado.
        </p>
        <template v-if="assisted.position"
          ><p>
            <strong>{{ assisted.position.status }}</strong>
          </p>
          <dl>
            <template
              v-for="[k, label] in [
                ['xml_cbs', 'CBS destacada no documento'],
                ['debit', 'Débito CBS apurado'],
                ['credit', 'Crédito CBS apurado'],
                ['appropriated', 'Crédito CBS apropriado'],
                ['xml_ibs', 'IBS destacado no documento'],
                ['ibs_change', 'Débito IBS em aberto'],
              ]"
              :key="k"
              ><dt>{{ label }}</dt>
              <dd>{{ renderValue('amount_cents', assisted.position[k]) }}</dd></template
            >
          </dl></template
        >
        <details v-if="assisted.rows.length">
          <summary>Histórico de fontes e versões</summary>
          <p v-for="(r, i) in assisted.rows" :key="i">
            {{ r.origin }} · {{ r.kind }} · {{ r.period }} · {{ dateTime(r.acquired) }}
          </p>
        </details>
      </div>
      <template #footer
        ><button
          v-if="detail._kind === 'transfer_out' && can(routine, 'edit')"
          class="button"
          @click="edit('transfer', detail)"
        >
          Confirmar recebimento no destino</button
        ><button
          v-if="!detail._control && !detail._receipt && can(routine, 'edit')"
          class="button primary"
          @click="edit('evidence', detail)"
        >
          Registrar valores comprovados</button
        ><button class="button" @click="detail = null">Fechar</button></template
      ></BaseModal
    >
    <Controls
      v-if="rule"
      :initial-kind="rule"
      :filters="filters"
      :item="item"
      @close="rule = ''"
      @saved="saved"
    />
  </section>
</template>
<style scoped>
.pa .page-heading,
.toolbar,
.grid header,
.grid footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  flex-wrap: wrap;
}
.filters,
.toolbar,
.grid header,
.grid footer {
  padding: 1rem;
}
.filters > .actions {
  margin-top: 1rem;
}
.metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(10rem, 1fr));
  gap: 0.75rem;
  margin-bottom: 1rem;
}
.metrics article {
  padding: 1rem;
}
.metrics strong {
  display: block;
  font-size: 1.35rem;
  margin-top: 0.5rem;
}
.grid,
.toolbar,
.filters {
  margin-bottom: 1rem;
}
.pa h3,
.pa h1 {
  margin: 0;
}
.grid header small {
  color: var(--muted);
}
.grid footer {
  justify-content: flex-end;
}
.grid footer span {
  margin-right: auto;
}
dl {
  display: grid;
  grid-template-columns: minmax(7rem, 12rem) 1fr;
  gap: 0.35rem;
}
dd {
  margin: 0;
  overflow-wrap: anywhere;
}
</style>
