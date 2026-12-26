<script setup>
import { ref, computed, watch } from 'vue';
import ProductPricingFields from './ProductPricingFields.vue';
import BaseModal from './BaseModal.vue';
import DateInput from './DateInput.vue';
import CompetenceInput from './CompetenceInput.vue';
import Picker from './ProductAnalysisPicker.vue';
import { api, scope, can, captureContext, contextMatches } from '../lib/workspace';
import { controls, routine } from '../lib/product-analysis';
const props = defineProps({
  filters: Object,
  initialKind: { type: String, default: 'opening' },
  item: Object,
  parameterOnly: Boolean,
});
const emit = defineEmits(['close', 'saved']);
const ctx = captureContext(),
  kind = ref(props.initialKind),
  master = ref([]),
  origin = ref([]),
  store = ref([]),
  saved = ref({}),
  busy = ref(false),
  error = ref('');
const form = ref({}),
  ready = ref(false);
const kinds = computed(() =>
  props.item
    ? [props.initialKind]
    : props.parameterOnly
      ? ['pricing', 'policy', 'operation', 'alias']
      : ['opening', 'count', 'adjust', 'coverage'],
);
const operations = {
  purchase: 'Compra',
  sale: 'Venda',
  purchase_return: 'Devolução de compra',
  sale_return: 'Devolução de venda',
  transfer_in: 'Transferência recebida',
  transfer_out: 'Transferência enviada',
  loss: 'Perda',
  other_in: 'Outra entrada',
  other_out: 'Outra saída',
  ignore: 'Sem movimento de estoque',
};
const mid = computed(() => Number(master.value[0]?.id || 0)),
  st = computed(() => Number(store.value[0]?.id || 0));
const key = computed(() => {
  const k = kind.value,
    v = form.value;
  if (k === 'alias') return 'alias:' + origin.value[0]?.id;
  if (['policy', 'pricing'].includes(k)) return k + ':' + mid.value + ':' + v.from;
  if (k === 'operation') return 'operation:' + v.cfop + ':' + v.from;
  if (k === 'coverage') return k + ':' + st.value + ':' + v.date;
  return [k, st.value, v.date, mid.value].join(':');
});
const current = computed(() =>
  kind.value === 'transfer'
    ? props.item?._transfer
    : kind.value === 'evidence'
      ? props.item?._evidence
      : kind.value === 'alias'
        ? origin.value[0]
        : saved.value[key.value],
);
const fields = {
  policy: [
    ['tax_rate', 'Tributos históricos sobre a venda (%)'],
    ['expense_rate', 'Despesas variáveis sobre a venda (%)'],
    ['purchase_credit', 'Crédito recuperável estimado sobre a compra (%)'],
    ['service_cost', 'Custo direto por unidade de serviço (R$)'],
  ],
  evidence: [
    ['credit', 'Crédito recuperável comprovado do item (R$)'],
    ['tax', 'Tributos próprios da venda (R$)'],
    ['expense', 'Despesas variáveis do item (R$)'],
    ['return_cost', 'Custo total rastreado da devolução, transferência ou serviço (R$)'],
  ],
};
function reset() {
  form.value = {
    date: props.filters.cut || props.filters.end + '-01',
    from: props.filters.start,
    cfop: '',
    event: 'purchase',
    factor: '1',
    quantity: '',
    unit_cost: '',
    reason: '',
  };
  master.value = [];
  origin.value = [];
  store.value = [];
}
watch(kind, reset, { immediate: true });
watch(
  current,
  (v) => {
    if (kind.value === 'pricing') {
      for (const k of [
        'regime',
        'inside',
        'ibs',
        'cbs',
        'taxable',
        'expense',
        'fixed_expense',
        'commission',
        'basis',
        'commission_basis',
        'buyer_credit',
        'margin_pct',
        'reason',
      ])
        form.value[k] = v?.[k] ?? '';
      return;
    }
    if (!v) return;
    if (kind.value === 'alias' && v.master_id) {
      master.value = [{ id: String(v.master_id), name: v.destination_name || String(v.master_id) }];
    }
    for (const k of [
      'factor',
      'quantity',
      'unit_cost',
      'event',
      'tax_rate',
      'expense_rate',
      'service_cost',
      'purchase_credit',
      'credit',
      'tax',
      'expense',
      'return_cost',
    ])
      form.value[k] = v[k] ?? '';
  },
  { immediate: true },
);
async function load() {
  try {
    saved.value = await api(scope('/product-analysis/controls', ctx.companyId));
    ready.value = true;
  } catch (e) {
    error.value = e.message;
  }
}
load();
async function save() {
  if (busy.value || !contextMatches(ctx)) return;
  busy.value = true;
  error.value = '';
  try {
    const data = {
      ...form.value,
      master_id: mid.value,
      store: st.value,
      version: current.value?.version || 0,
    };
    if (kind.value === 'pricing' && data.regime === 'das')
      Object.assign(data, { ibs: '0', cbs: '0', taxable: '0' });
    if (kind.value === 'alias') {
      data.origin = origin.value[0]?.id;
    }
    if (['evidence', 'transfer'].includes(kind.value)) {
      Object.assign(data, {
        document_id: props.item._doc,
        document_version: props.item._version,
        position: props.item._position,
      });
    }
    await api(scope('/product-analysis/controls/' + kind.value, ctx.companyId), {
      method: 'PUT',
      body: data,
      context: ctx,
    });
    if (contextMatches(ctx)) emit('saved');
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <BaseModal
    :title="parameterOnly ? 'Premissas de precificação' : 'Controles de estoque'"
    wide
    @close="$emit('close')"
    ><form id="pa-control" @submit.prevent="save">
      <div class="form-grid">
        <label
          >Operação<select v-model="kind">
            <option v-for="k in kinds" :key="k" :value="k">{{ controls[k] }}</option>
          </select></label
        >
        <template v-if="['opening', 'count', 'adjust', 'coverage', 'transfer'].includes(kind)"
          ><label>Data de corte<DateInput v-model="form.date" required /></label>
          <Picker
            v-model="store"
            kind="stores"
            :label="kind === 'transfer' ? 'Estabelecimento de destino' : 'Estabelecimento'"
            :filters="{ ...filters, store: '' }"
            single
          /><small>Sem seleção utiliza o contexto principal da empresa.</small></template
        >
        <Picker
          v-if="kind === 'alias'"
          v-model="origin"
          kind="origins"
          label="Item de origem"
          :filters="filters"
          single
        />
        <Picker
          v-if="['alias', 'pricing', 'policy', 'opening', 'count', 'adjust'].includes(kind)"
          v-model="master"
          kind="masters"
          :label="['policy', 'pricing'].includes(kind) ? 'Produto específico (opcional)' : 'Produto interno'"
          :filters="filters"
          single
        />
        <label v-if="kind === 'alias'"
          >Unidades internas por unidade da origem<input
            v-model="form.factor"
            type="number"
            min="0.00000001"
            step="any"
            required
        /></label>
        <label v-if="['pricing', 'policy', 'operation'].includes(kind)"
          >Vigência a partir de<CompetenceInput v-model="form.from" required
        /></label>
        <template v-if="kind === 'pricing'">
          <ProductPricingFields :form="form" />
          <label
            >Margem-alvo (% do preço de referência)<input
              type="number"
              min="0"
              max="100"
              step="any"
              v-model="form.margin_pct"
              placeholder="Usar margem por unidade do histórico"
          /></label>
        </template>
        <label v-if="kind === 'coverage'"
          >Movimentações conferidas desde<DateInput v-model="form.from" required
        /></label>
        <template v-if="kind === 'operation'"
          ><label
            >CFOP escriturado<input
              v-model="form.cfop"
              required
              pattern="[123567][0-9]{3}"
              maxlength="4" /></label
          ><label
            >Natureza<select v-model="form.event">
              <option v-for="(label, k) in operations" :key="k" :value="k">{{ label }}</option>
            </select></label
          ></template
        >
        <label v-if="['opening', 'count', 'adjust'].includes(kind)"
          >Quantidade em unidades internas<input
            type="number"
            step="any"
            min="0"
            v-model="form.quantity"
            required
        /></label>
        <label v-if="['opening', 'adjust'].includes(kind)"
          >Custo médio unitário no corte (R$)<input
            type="number"
            step="any"
            min="0"
            v-model="form.unit_cost"
            required
        /></label>
        <label v-for="[k, label] in fields[kind] || []" :key="k"
          >{{ label }}<input type="number" min="0" step="any" v-model="form[k]" placeholder="Sem informação"
        /></label>
        <label>Fonte ou justificativa<input v-model="form.reason" required maxlength="500" /></label>
      </div>
      <p v-if="kind === 'coverage'" class="message">
        Confirme a cobertura somente após conferir entradas, saídas, devoluções e transferências do
        estabelecimento.
      </p>
      <p v-if="kind === 'adjust'" class="message">
        Um ajuste aprovado usa a contagem registrada na mesma data e conserva a evidência anterior.
      </p>
      <p v-if="kind === 'policy'" class="message">
        Campos vazios indicam informação desconhecida. Informe zero quando a ausência de custo ou tributo
        tiver sido confirmada.
      </p>
      <p v-if="error" class="message error" role="alert">{{ error }}</p>
    </form>
    <template #footer
      ><button class="button" @click="$emit('close')">Cancelar</button
      ><button
        class="button primary"
        form="pa-control"
        type="submit"
        :disabled="busy || !ready || !can(routine, 'edit')"
      >
        Salvar
      </button></template
    ></BaseModal
  >
</template>
