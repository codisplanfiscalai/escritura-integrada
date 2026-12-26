<script setup>
import { computed, ref, watch, onDeactivated } from 'vue';
import BaseModal from '../components/BaseModal.vue';
import Icon from '../components/Icon.vue';
import DateInput from '../components/DateInput.vue';
import CompetenceInput from '../components/CompetenceInput.vue';
import PricingDashboard from '../components/PricingDashboard.vue';
import {
  selection,
  scenario as selectedScenario,
  movementSide,
  apiFilters,
  contextSources,
  workspacePeriod,
  rangeLabel,
} from '../lib/product-analysis-context';
import ReportPdfPreview from '../components/ReportPdfPreview.vue';
import TableView from '../components/ProductAnalysisTable.vue';
import Picker from '../components/ProductAnalysisPicker.vue';
import Controls from '../components/ProductAnalysisControls.vue';
import ExportQueue from '../components/ProductAnalysisExports.vue';
import Projection from '../components/ProductAnalysisProjection.vue';
import {
  state,
  navigate,
  api,
  scope,
  useResource,
  can,
  captureContext,
  contextMatches,
  saveDownload,
  notify,
} from '../lib/workspace';
import { query, models, renderValue, routine } from '../lib/product-analysis';
import { dateTime } from '../lib/format';

const props = defineProps({
  section: { type: String, default: 'dashboard' },
  pageTitle: { type: String, default: 'Painel de precificação' },
});
const tab = computed(() => props.section);
const isStock = computed(() => ['stock-reports', 'movements', 'inventory', 'abcd'].includes(tab.value));
const isReport = computed(() => ['stock-reports', 'reports'].includes(tab.value));
const report = ref(tab.value === 'stock-reports' ? 'inventory' : 'summary');
const reportModels = computed(() =>
  Object.fromEntries(
    (isStock.value
      ? ['inventory', 'abcd', 'movements']
      : ['summary', 'purchases', 'sales', 'margin_curve', 'projection']
    ).map((key) => [key, models[key]]),
  ),
);
const model = computed(() =>
  isReport.value
    ? report.value
    : { margins: 'sales', 'margin-curve': 'margin_curve' }[tab.value] || tab.value,
);
const rule = ref(''),
  item = ref(null),
  detail = ref(null),
  pdf = ref(''),
  downloadError = ref('');
const expandedColumns = ref(false);
const pricingRevision = ref(0);
const tableColumns = computed(() => {
  if (tab.value === 'margins')
    return [
      'name',
      'sales_cents',
      'price_cents',
      'net_revenue_cents',
      'cost_cents',
      'expense_cents',
      'margin_cents',
      'margin_pct',
      'margin_status',
    ];
  if (tab.value === 'movements')
    return ['date', 'document', 'name', 'participant', 'event', 'quantity', 'unit', 'amount_cents'];
  if (tab.value === 'inventory')
    return ['name', 'store', 'unit', 'balance', 'average_cents', 'inventory_cents', 'physical', 'difference'];
  if (tab.value === 'abcd')
    return ['name', 'unit', 'class', 'criterion_value', 'share', 'accumulated', 'average_stock', 'turnover'];
  if (tab.value === 'dashboard') return ['name', 'purchased', 'sold', 'unit', 'sales_cents', 'margin_cents'];
  if (model.value === 'margin_curve') return ['name', 'class', 'margin_cents', 'share', 'accumulated'];
  if (tab.value === 'purchases' && !expandedColumns.value) {
    const groups = options.value.order === 'supplier' ? ['supplier', 'name'] : ['name', 'supplier'];
    return [...groups, 'quantity', 'unit', 'purchase_cents', 'average_cents', 'last_cents', 'last_date'];
  }
  return undefined;
});
const page = ref(1),
  relatedPage = ref(1),
  size = 50;
const showFilters = ref(false),
  filterError = ref('');
function initialOptions() {
  return {
    cut: '',
    order: 'product',
    criterion: tab.value === 'margin-curve' ? 'margin' : 'sales',
    limits: '70,90,97',
    class: '',
  };
}
const options = ref(initialOptions()),
  draft = ref({}),
  products = ref([]),
  suppliers = ref([]),
  stores = ref([]);
const filters = computed(() => ({
  ...apiFilters(selection.value),
  ...(model.value === 'inventory' || model.value === 'abcd' ? { cut: options.value.cut } : {}),
  ...(['abcd', 'margin_curve'].includes(model.value)
    ? {
        criterion: model.value === 'margin_curve' ? 'margin' : options.value.criterion,
        limits: options.value.limits,
        class: options.value.class,
      }
    : {}),
  ...(model.value === 'purchases' ? { order: options.value.order } : {}),
  ...(model.value === 'movements' ? { side: movementSide.value } : {}),
}));
const customPeriod = ref(false);
const draftPeriod = computed(() =>
  customPeriod.value ? { start: draft.value.start, end: draft.value.end } : workspacePeriod.value,
);
const pickerFilters = computed(() => ({
  ...draftPeriod.value,
  store: stores.value[0]?.id || '',
  products: products.value.map((x) => x.id),
  suppliers: suppliers.value.map((x) => x.id),
}));
function openFilters() {
  const current = selection.value;
  customPeriod.value = !!current.customPeriod;
  draft.value = {
    ...(current.customPeriod || workspacePeriod.value),
    ...options.value,
    side: movementSide.value,
  };
  products.value = [...current.products];
  suppliers.value = [...current.suppliers];
  stores.value = [...current.stores];
  filterError.value = '';
  showFilters.value = true;
}
function apply() {
  const { start, end, side, ...specific } = draft.value;
  if (customPeriod.value && (!start || !end || start > end)) {
    filterError.value = 'A competência final deve ser igual ou posterior à inicial.';
    return;
  }
  if (['abcd', 'margin_curve'].includes(model.value) && !validLimits(specific.limits)) {
    filterError.value = 'Informe três limites crescentes entre 0 e 100, separados por vírgula.';
    return;
  }
  selection.value = {
    customPeriod: customPeriod.value ? { start, end } : null,
    products: products.value,
    suppliers: suppliers.value,
    stores: stores.value,
  };
  if (['abcd', 'margin_curve'].includes(model.value))
    specific.limits = specific.limits
      .split(',')
      .map((part) => part.trim())
      .join(',');
  options.value = specific;
  if (model.value === 'movements') movementSide.value = side;
  showFilters.value = false;
}
function validLimits(value) {
  const parts = value.split(',').map((part) => part.trim());
  if (!parts.every((part) => /^\d{1,3}(\.\d{1,8})?$/.test(part))) return false;
  const n = parts.map(Number);
  return n.length === 3 && 0 < n[0] && n[0] < n[1] && n[1] < n[2] && n[2] < 100;
}
function annual() {
  const year = (draft.value.start || state.period).slice(0, 4);
  draft.value.start = year + '-01';
  draft.value.end = year + '-12';
  draft.value.cut = '';
}
function closeDialogs() {
  rule.value = '';
  item.value = null;
  detail.value = null;
  pdf.value = '';
  showFilters.value = false;
}
watch(
  contextSources,
  () => {
    closeDialogs();
    options.value = initialOptions();
    report.value = tab.value === 'stock-reports' ? 'inventory' : 'summary';
  },
  { flush: 'sync' },
);
onDeactivated(closeDialogs);
watch([filters, report, selectedScenario], () => {
  page.value = 1;
  relatedPage.value = 1;
  pdf.value = '';
  downloadError.value = '';
});
const path = (tail = '') => scope('/product-analysis' + tail);
const { data, loading, error, reload } = useResource(
  async () => {
    if (!state.companyId) return {};
    if (model.value === 'projection') {
      const cid = state.companyId,
        id = selectedScenario.value;
      const [saved, snapshot] = await Promise.all([
        api(scope('/product-analysis/scenarios', cid)),
        id ? api(scope('/product-analysis/scenarios/' + id, cid)) : null,
      ]);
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
const displayedRows = computed(() => {
  if (tab.value !== 'margins') return data.value.rows;
  return (data.value.rows || []).map((row) => {
    const pending = [
      [row.cost_cents, 'custo vendido'],
      [row.net_revenue_cents, 'tributos'],
      [row.expense_cents, 'despesas variáveis'],
    ]
      .filter(([value]) => value == null)
      .map(([, label]) => label);
    return { ...row, margin_status: pending.length ? 'Conferir ' + pending.join(', ') : 'Calculada' };
  });
});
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
  const ctx = captureContext(),
    requested = reportQuery.value.toString();
  try {
    const blob = await api(url, { responseType: 'blob' });
    if (contextMatches(ctx) && requested === reportQuery.value.toString()) saveDownload(blob, filename);
  } catch (e) {
    if (contextMatches(ctx)) downloadError.value = e.message;
  }
}
function savedScenario(id) {
  selectedScenario.value = id;
  navigate('pricing-reports');
  notify('Cenário salvo.');
}
watch(
  selectedScenario,
  (id) => {
    if (id && tab.value === 'reports') report.value = 'projection';
  },
  { immediate: true },
);
function drill(row, side = '') {
  selection.value = {
    ...selection.value,
    products: [{ id: row.sku, name: row.name }],
    suppliers: row._supplier ? [{ id: row._supplier, name: row.supplier }] : selection.value.suppliers,
  };
  movementSide.value = row._supplier ? 'entry' : side;
  navigate('stock-movements');
}
function inspectProduct(row) {
  selection.value = { ...selection.value, products: [{ id: row.sku, name: row.name }] };
  navigate('pricing-margins');
}
function simulate(row) {
  selection.value = { ...selection.value, products: [{ id: row.sku, name: row.name }] };
  navigate('pricing-projection');
}
function edit(k, e = null) {
  rule.value = k;
  item.value = e;
}
function saved() {
  pricingRevision.value++;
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
  <section class="view pa">
    <header class="view-heading">
      <div>
        <div class="eyebrow">{{ isStock ? 'Estoque' : 'Precificação' }}</div>
        <h1>{{ pageTitle }}</h1>
      </div>
      <div class="actions">
        <button v-if="tab === 'inventory' && can(routine, 'edit')" class="button" @click="edit('opening')">
          <Icon name="boxes" />Controles de estoque
        </button>
        <button
          v-if="tab === 'projection' && can(routine, 'edit') && can('fiscal.parameters', 'edit')"
          class="button"
          @click="edit('pricing')"
        >
          <Icon name="settings" />Premissas
        </button>
        <button class="button" @click="openFilters"><Icon name="filter" />Filtros</button>
      </div>
    </header>
    <div class="selection-strip" aria-label="Filtros aplicados">
      <span class="badge neutral"
        ><Icon name="calendar" :size="14" />{{
          selection.customPeriod ? 'Período personalizado' : 'Período do F8'
        }}
        · {{ rangeLabel(filters) }}</span
      >
      <span class="badge neutral">{{ selection.stores[0]?.name || 'Todos os estabelecimentos' }}</span>
      <span
        v-for="item in [...selection.products, ...selection.suppliers]"
        :key="item"
        class="badge neutral"
        >{{ item.name }}</span
      >
      <span v-if="filters.cut" class="badge neutral">Corte em {{ renderValue('date', filters.cut) }}</span>
      <span v-if="['abcd', 'margin_curve'].includes(model)" class="badge neutral"
        >{{
          { sales: 'Faturamento', margin: 'Margem de contribuição', quantity: 'Quantidade vendida' }[
            filters.criterion
          ]
        }}
        · {{ filters.class || 'Todas as classes' }}</span
      >
      <span v-if="model === 'movements' && filters.side" class="badge neutral">{{
        filters.side === 'entry' ? 'Compras e devoluções' : 'Vendas e devoluções'
      }}</span>
    </div>
    <BaseModal v-if="showFilters" :title="'Filtros · ' + pageTitle" wide @close="showFilters = false">
      <form :id="'filters-' + section" @submit.prevent="apply">
        <div class="period-source">
          <span
            ><Icon name="calendar" :size="16" /> Período do F8
            <strong>{{ rangeLabel(workspacePeriod) }}</strong></span
          >
          <label class="check-label"
            ><input type="checkbox" v-model="customPeriod" @change="filterError = ''" />Usar outro período
            nesta análise</label
          >
        </div>
        <div v-if="customPeriod" class="range-fields">
          <label>Competência inicial<CompetenceInput v-model="draft.start" required /></label>
          <label>Competência final<CompetenceInput v-model="draft.end" required /></label>
          <button class="button" type="button" @click="annual"><Icon name="calendar" />Ano inteiro</button>
        </div>
        <div class="form-grid selection-fields">
          <label v-if="['inventory', 'abcd'].includes(model)"
            >Data de corte<DateInput v-model="draft.cut"
          /></label>
          <Picker
            class="store-picker"
            kind="stores"
            v-model="stores"
            label="Estabelecimento"
            :filters="pickerFilters"
            single
          />
          <Picker kind="products" v-model="products" label="Produtos" :filters="pickerFilters" />
          <Picker kind="suppliers" v-model="suppliers" label="Fornecedores" :filters="pickerFilters" />
          <label v-if="model === 'purchases'"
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
          ><template v-if="['abcd', 'margin_curve'].includes(model)"
            ><label v-if="model === 'abcd'"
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
        <p v-if="filterError" class="message error" role="alert">{{ filterError }}</p>
      </form>
      <template #footer
        ><button class="button" @click="showFilters = false">Cancelar</button
        ><button class="button primary" :form="'filters-' + section" type="submit">
          Aplicar filtros
        </button></template
      >
    </BaseModal>
    <section>
      <div v-if="isReport" class="panel toolbar">
        <label
          >Modelo de relatório<select v-model="report">
            <option v-for="(label, k) in reportModels" :key="k" :value="k">{{ label }}</option>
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
      <ExportQueue v-if="isReport" :models-in-area="reportModels" ref="queue" @preview="pdf = $event" />
      <p v-if="downloadError" class="message error">{{ downloadError }}</p>
      <ReportPdfPreview v-if="pdf" :url="pdf" :title="models[report]" @close="pdf = ''" />
      <p v-if="loading" role="status">Consultando a escrituração…</p>
      <div v-if="error" role="alert" class="message error">
        {{ error }} <button class="text-button" @click="reload">Tentar novamente</button>
      </div>
      <Projection
        v-if="tab === 'projection'"
        :filters="filters"
        :revision="pricingRevision"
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
        <PricingDashboard v-if="tab === 'dashboard'" :data="data" @product="inspectProduct" />
        <details v-if="data.pending_count" class="panel filters">
          <summary>{{ data.pending_count }} pendência(s) na escrituração do recorte</summary>
          <TableView :rows="data.pending" :labels="data.columns" :columns="['date', 'document', 'reason']" />
          <p v-if="data.pending_count > data.pending.length">
            Exibindo as primeiras {{ data.pending.length }} ocorrências.
          </p>
        </details>
        <article class="panel grid">
          <header class="panel-heading">
            <div>
              <h2>
                {{
                  tab === 'dashboard'
                    ? 'Produtos no período'
                    : tab === 'margins'
                      ? 'Margem de contribuição por produto'
                      : tab === 'margin-curve'
                        ? 'Classificação por contribuição'
                        : models[model]
                }}
              </h2>
              <p>
                {{
                  tab === 'dashboard'
                    ? 'Compras, vendas e margem dos produtos movimentados.'
                    : 'Traços indicam informação insuficiente na escrituração.'
                }}
              </p>
            </div>
            <button
              v-if="tab === 'purchases'"
              class="text-button"
              :aria-pressed="expandedColumns"
              @click="expandedColumns = !expandedColumns"
            >
              {{ expandedColumns ? 'Resumir colunas' : 'Detalhar valores' }}
            </button>
          </header>
          <TableView
            :rows="displayedRows"
            :columns="tableColumns"
            :product-cell="!!tableColumns"
            :labels="{ ...data.columns, margin_status: 'Situação da margem' }"
            :action="
              model === 'movements'
                ? 'Ver item'
                : tab === 'dashboard'
                  ? 'Movimentações'
                  : tab === 'purchases'
                    ? 'Ver entradas'
                    : tab === 'margins'
                      ? 'Simular preço'
                      : ''
            "
            @open="
              model === 'movements'
                ? openDetail($event)
                : tab === 'margins'
                  ? simulate($event)
                  : drill($event)
            "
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
          <header class="panel-heading">
            <div>
              <h2>Vendas dos mesmos produtos no período</h2>
              <p>Vendas consolidadas por produto, incluindo as devoluções do período.</p>
            </div>
          </header>
          <TableView
            :rows="data.related.rows"
            :columns="
              expandedColumns
                ? undefined
                : ['name', 'sold', 'unit', 'price_cents', 'sales_cents', 'cost_cents', 'margin_cents']
            "
            :product-cell="!expandedColumns"
            :labels="data.columns"
            action="Ver vendas"
            @open="drill($event, 'sale')"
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
            'store',
            'participant',
            'credit_cents',
            'tax_cents',
            'expense_cents',
            'transfer',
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
      :parameter-only="rule === 'pricing'"
      :filters="filters"
      :item="item"
      @close="rule = ''"
      @saved="saved"
    />
  </section>
</template>
<style scoped>
.selection-strip,
.range-fields {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.period-source {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-bottom: 16px;
}
.period-source > span,
.period-source .check-label {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}
.period-source .check-label input {
  width: auto;
  min-height: 0;
}
.store-picker {
  grid-column: 1/-1;
}
.selection-fields {
  align-items: start;
}
.range-fields {
  align-items: flex-end;
}
.range-fields label {
  flex: 1;
  min-width: 135px;
}
.range-fields button {
  flex: none;
}
.pa {
  min-width: 0;
}
.grid {
  min-width: 0;
  overflow: hidden;
}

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
