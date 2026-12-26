<script setup>
import { computed, ref, watch } from 'vue';
import CompetenceInput from './CompetenceInput.vue';
import PricingFields from './ProductPricingFields.vue';
import TableView from './ProductAnalysisTable.vue';
import { api, scope, can, captureContext, contextMatches, state, useResource } from '../lib/workspace';
import { uid, money, date } from '../lib/format';
import { query, renderValue, routine } from '../lib/product-analysis';

const props = defineProps({ filters: { type: Object, required: true }, labels: Object, revision: Number });
const emit = defineEmits(['saved']);
const target = ref(''),
  page = ref(1),
  sku = ref(''),
  form = ref(null),
  manual = ref(null);
const issue = ref(''),
  busy = ref(false);
let generation = 0,
  requestId = '';
const supplier = ref('');
const size = 25;
function discard() {
  generation++;
  form.value = null;
  manual.value = null;
  busy.value = false;
  issue.value = '';
  requestId = uid();
}
watch(
  () => [props.filters.end, state.companyId],
  () => {
    const [year, month] = props.filters.end.split('-').map(Number);
    target.value = month === 12 ? year + 1 + '-01' : year + '-' + String(month + 1).padStart(2, '0');
  },
  { immediate: true },
);
watch(
  () => [props.filters, target.value, props.revision, state.companyId, state.period],
  () => {
    supplier.value = '';
    sku.value = '';
    page.value = 1;
    discard();
  },
);
const validTarget = computed(() => target.value && target.value > props.filters.end);
const { data, loading, error, reload } = useResource(
  async () => {
    if (!validTarget.value || !state.companyId) return { rows: [], count: 0 };
    return api(
      scope(
        '/product-analysis/automatic-pricing?' +
          query({
            ...props.filters,
            target: target.value,
            page: page.value,
            size,
            for_sku: sku.value || props.filters.products?.[0],
            supplier: supplier.value,
          }),
      ),
    );
  },
  { rows: [], count: 0 },
  () => [props.filters, target.value, page.value, props.revision, supplier.value],
);
const item = computed(
  () =>
    data.value.rows.find((r) => r.sku === sku.value) || (data.value.count === 1 ? data.value.rows[0] : null),
);
watch(item, discard);
const result = computed(() => (form.value ? manual.value : item.value?.result));
const asMoney = (v) => (v == null ? '—' : money(Math.round(Number(v) * 100)));
const rows = computed(() =>
  data.value.rows.map((r) => ({
    sku: r.sku,
    code: r.code,
    name: r.name,
    reference: asMoney(r.inputs.current_price),
    cost: asMoney(r.inputs.unit_cost),
    suggested_cents: r.suggested_cents,
    status: r.result ? 'Calculado' : 'Dados pendentes',
  })),
);
const fields = {
  current_price: 'Preço de referência',
  unit_cost: 'Custo de reposição',
  target_margin: 'Margem-alvo por unidade',
  regime: 'Regime projetado',
  inside: 'Tributos por dentro / DAS',
  ibs: 'IBS por fora',
  cbs: 'CBS por fora',
  taxable: 'Parcela tributável',
  expense: 'Despesas variáveis',
  fixed_expense: 'Despesa fixa por unidade',
  commission: 'Comissão',
  buyer_credit: 'Crédito do adquirente',
  basis: 'Base das despesas',
  commission_basis: 'Base da comissão',
};
function premiseValue(key, value) {
  if (['unit_cost', 'current_price', 'target_margin', 'fixed_expense'].includes(key)) return asMoney(value);
  const options = {
    regular: 'Regime regular',
    das: 'Integral no DAS',
    simples_regular: 'Simples com IBS/CBS no regime regular',
    operation: 'Valor da operação',
    total: 'Total ao cliente',
  };
  return options[value] || Number(value).toLocaleString('pt-BR', { maximumFractionDigits: 6 }) + '%';
}
function openItem(row) {
  supplier.value = '';
  sku.value = row.sku;
}
function adjust() {
  discard();
  form.value = { ...item.value.inputs };
}
watch(
  form,
  () => {
    manual.value = null;
    issue.value = '';
    requestId = uid();
  },
  { deep: true },
);
function manualInputs() {
  const s = { ...form.value };
  if (s.regime === 'das') Object.assign(s, { ibs: '0', cbs: '0', taxable: '0' });
  if (['ibs', 'cbs'].every((k) => s[k] !== '' && s[k] != null && Number(s[k]) === 0)) s.taxable = '0';
  for (const [k, base] of [
    ['expense', 'basis'],
    ['commission', 'commission_basis'],
  ]) {
    if (s[k] !== '' && s[k] != null && Number(s[k]) === 0 && !s[base]) s[base] = 'operation';
  }
  return s;
}
async function run(save = false) {
  if (busy.value || !item.value) return;
  const token = ++generation,
    ctx = captureContext();
  const s = form.value
    ? manualInputs()
    : { sku: item.value.sku, target: target.value, supplier: item.value.inputs.supplier };
  const missing = form.value
    ? Object.keys(fields).filter((k) => !['buyer_credit', 'fixed_expense'].includes(k) && (s[k] == null || s[k] === ''))
    : [];
  if (missing.length) {
    issue.value = 'Confira os campos sem informação. ' + missing.map((k) => fields[k]).join(', ') + '.';
    return;
  }
  busy.value = true;
  issue.value = '';
  try {
    if (save) {
      const saved = await api(scope('/product-analysis/scenarios', ctx.companyId), {
        method: 'POST',
        context: ctx,
        body: {
          mode: form.value ? 'manual' : 'automatic',
          filters: props.filters,
          premises: s,
          request_id: requestId,
          preview_hash: result.value.preview_hash,
        },
      });
      if (token === generation && contextMatches(ctx)) emit('saved', saved.id);
    } else {
      const preview = await api(
        scope('/product-analysis/projection?' + query({ ...props.filters, ...s }), ctx.companyId),
      );
      if (token === generation && contextMatches(ctx)) manual.value = preview;
    }
  } catch (e) {
    if (token === generation) issue.value = e.message;
  } finally {
    if (token === generation) busy.value = false;
  }
}
</script>
<template>
  <article class="panel projection">
    <header class="panel-heading">
      <h2>Precificação automática</h2>
      <label>Competência projetada<CompetenceInput v-model="target" required /></label>
    </header>
    <p v-if="!validTarget" class="message" role="status">
      Informe uma competência posterior ao período analisado.
    </p>
    <p v-else-if="error" class="message error" role="alert">
      {{ error }} <button class="text-button" @click="reload">Tentar novamente</button>
    </p>
    <p v-else-if="loading" role="status">Calculando os preços do período…</p>
    <template v-else>
      <TableView
        v-if="data.count !== 1"
        :rows="rows"
        :columns="['name', 'reference', 'cost', 'suggested_cents', 'status']"
        product-cell
        :labels="{
          reference: 'Preço de referência',
          cost: 'Custo de reposição',
          suggested_cents: 'Preço sugerido',
          status: 'Situação',
        }"
        action="Ver cálculo"
        @open="openItem"
      />
      <footer v-if="data.count > size" class="actions">
        <span>{{ data.count }} produtos · Página {{ page }}</span>
        <button
          class="button small"
          :disabled="page === 1"
          @click="
            page--;
            sku = '';
          "
        >
          Anterior
        </button>
        <button
          class="button small"
          :disabled="page * size >= data.count"
          @click="
            page++;
            sku = '';
          "
        >
          Próxima
        </button>
      </footer>
      <section v-if="item" class="detail">
        <header class="panel-heading">
          <div>
            <h3>{{ item.name }}</h3>
            <small>{{ item.code }} · {{ item.unit }}</small>
          </div>
          <button v-if="!form" class="button" @click="adjust">Ajustar manualmente</button>
          <button v-else class="button" @click="discard">Voltar ao automático</button>
        </header>
        <label v-if="!form && item.suppliers.length > 1" class="supplier"
          >Fornecedor de reposição
          <select
            :value="supplier"
            @change="
              sku = item.sku;
              supplier = $event.target.value;
            "
          >
            <option value="">Última compra entre os fornecedores</option>
            <option v-for="vendor in item.suppliers" :key="vendor.id" :value="vendor.id">
              {{ vendor.name }}
            </option>
          </select></label
        >
        <template v-if="!form">
          <details v-if="item.suppliers.length">
            <summary>Comparar últimas compras por fornecedor (valor unitário)</summary>
            <p class="field-help">Crédito e custo conforme a evidência histórica revisada; não representam crédito de teste ou disponibilidade em caixa.</p>
            <table><thead><tr><th>Fornecedor</th><th>Compra</th><th>Bruto</th><th>Crédito</th><th>Líquido</th></tr></thead>
              <tbody><tr v-for="vendor in item.suppliers" :key="vendor.id"><td>{{ vendor.name }}</td><td>{{ date(vendor.date) }}</td>
                <td>{{ vendor.gross_cents == null ? '—' : money(vendor.gross_cents) }}</td>
                <td>{{ vendor.credit_cents == null ? '—' : money(vendor.credit_cents) }}</td>
                <td>{{ vendor.net_cents == null ? '—' : money(vendor.net_cents) }}</td></tr></tbody></table>
          </details>
          <dl class="values">
            <div v-if="item.result" class="suggested-price">
              <dt>Preço sugerido por unidade</dt>
              <dd>{{ renderValue('suggested_cents', item.suggested_cents) }}</dd>
              <small>Total ao cliente para preservar a margem-alvo</small>
            </div>
            <div v-for="k in ['current_price', 'unit_cost', 'target_margin']" :key="k">
              <dt>{{ fields[k] }}</dt>
              <dd>{{ asMoney(item.inputs[k]) }}</dd>
              <small>{{ item.sources[k] }}</small>
            </div>
          </dl>
          <div v-if="!item.result" class="message" role="status">
            <strong>Dados pendentes para sugerir o preço</strong>
            <p v-for="problem in item.problems" :key="problem">{{ problem }}</p>
            <p v-if="item.purchase && !item.inputs.unit_cost">
              {{ item.purchase.origin }} · Custo bruto unitário
              {{ renderValue('gross_cents', item.purchase.gross_cents) }}
            </p>
            <p v-if="item.missing.length">{{ item.missing.join(' · ') }}</p>
          </div>
          <details>
            <summary>Memória das premissas</summary>
            <table>
              <thead>
                <tr>
                  <th>Componente</th>
                  <th>Valor</th>
                  <th>Origem</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(source, k) in item.sources" :key="k">
                  <td>{{ fields[k] }}</td>
                  <td>{{ premiseValue(k, item.inputs[k]) }}</td>
                  <td>{{ source }}</td>
                </tr>
              </tbody>
            </table>
          </details>
        </template>
        <form v-else @submit.prevent="run()">
          <fieldset :disabled="busy">
            <div class="form-grid">
              <label v-for="k in ['current_price', 'unit_cost', 'target_margin']" :key="k"
                >{{ fields[k] }} (R$)
                <input
                  v-model="form[k]"
                  type="number"
                  step="any"
                  :min="k === 'target_margin' ? undefined : 0"
              /></label>
              <PricingFields :form="form" />
            </div>
          </fieldset>
          <footer class="actions">
            <button class="button primary" :disabled="busy">Calcular ajuste</button>
          </footer>
        </form>
        <template v-if="result">
          <p v-if="result.rtc_test_period" class="message info" role="status">
            <span>Janeiro e fevereiro de 2027: IBS/CBS apenas em teste, sem acréscimo ao preço nem crédito ao adquirente.
            Tributos anteriores continuam conforme as premissas. Destaque simulado (manter preço):
            {{ money(result.test_highlight_cents.keep) }}; preservar margem: {{ money(result.test_highlight_cents.preserve) }}.
            <a :href="result.rtc_transition.source" target="_blank" rel="noopener noreferrer">Calendário vigente</a>.</span>
          </p>
          <TableView :rows="result.rows" :labels="labels" />
          <p v-if="result.impact_cents != null">
            Impacto de manter o preço sobre a margem no volume do período
            <strong>{{ renderValue('impact_cents', result.impact_cents) }}</strong>
          </p>
          <p v-if="!result.rtc_test_period && (result.premises.buyer_credit == null || result.premises.buyer_credit === '')">
            Crédito do adquirente pendente de informação.
          </p>
          <footer class="actions">
            <button v-if="can(routine, 'create')" class="button primary" :disabled="busy" @click="run(true)">
              Salvar cenário
            </button>
          </footer>
        </template>
        <p v-if="issue" class="message error" role="alert">{{ issue }}</p>
      </section>
    </template>
  </article>
</template>
<style scoped>
.projection {
  padding: 1rem;
  margin-bottom: 1rem;
}
.projection .panel-heading {
  padding: 0 0 1rem;
  align-items: center;
  gap: 1rem;
  flex-wrap: wrap;
}
.projection .panel-heading label {
  max-width: 12rem;
}
.detail,
.projection footer,
.projection details {
  margin-top: 1rem;
}
.values {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr));
  gap: 1rem;
}
.supplier {
  max-width: 26rem;
}
.values .suggested-price dd {
  color: var(--primary);
  font-size: 1.25rem;
}
.values dd {
  margin: 0.3rem 0;
  font-weight: 650;
}
.detail details {
  margin-bottom: 1rem;
  overflow-x: auto;
}
.detail fieldset {
  border: 0;
  padding: 0;
  margin: 0;
}
</style>
