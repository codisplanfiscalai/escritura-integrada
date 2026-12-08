<script setup>
import { computed, ref, watch } from 'vue';
import CompetenceInput from './CompetenceInput.vue';
import Picker from './ProductAnalysisPicker.vue';
import TableView from './ProductAnalysisTable.vue';
import { api, scope, can, captureContext, contextMatches } from '../lib/workspace';
import { uid } from '../lib/format';
import { query, renderValue, routine } from '../lib/product-analysis';

const props = defineProps({ filters: { type: Object, required: true }, labels: Object, selection: Object });
const emit = defineEmits(['saved']);
const step = ref(1),
  products = ref([]),
  suppliers = ref([]),
  form = ref({}),
  result = ref(null),
  error = ref(''),
  busy = ref(false),
  requestId = ref('');
const percentages = [
  ['inside', 'Tributos por dentro / DAS'],
  ['ibs', 'IBS por fora'],
  ['cbs', 'CBS por fora'],
  ['taxable', 'Parcela tributável da operação'],
  ['expense', 'Despesas variáveis'],
  ['commission', 'Comissão'],
  ['buyer_credit', 'Crédito do adquirente¹'],
];
const premises = computed(() => ({
  ...form.value,
  sku: products.value[0]?.id,
  supplier: suppliers.value[0]?.id || '',
}));
let generation = 0;
function reset() {
  generation++;
  busy.value = false;
  step.value = 1;
  error.value = '';
  result.value = null;
  products.value = props.selection?.products.length === 1 ? [...props.selection.products] : [];
  suppliers.value = props.selection?.suppliers.length === 1 ? [...props.selection.suppliers] : [];
  const [year, month] = props.filters.end.split('-').map(Number);
  form.value = {
    target: month === 12 ? year + 1 + '-01' : year + '-' + String(month + 1).padStart(2, '0'),
    unit_cost: '',
    current_price: '',
    target_margin: '',
    regime: 'regular',
    basis: 'operation',
    commission_basis: 'operation',
    inside: '',
    ibs: '',
    cbs: '',
    taxable: '100',
    expense: '',
    commission: '',
    buyer_credit: '',
  };
}
watch(() => props.filters, reset, { immediate: true });
async function next() {
  error.value = '';
  if (step.value === 1) {
    if (!products.value.length) {
      error.value = 'Selecione o produto.';
      return;
    }
    step.value = 2;
    return;
  }
  const token = ++generation,
    ctx = captureContext();
  busy.value = true;
  try {
    if (step.value === 2) {
      const p = query({ ...props.filters, ...premises.value });
      const d = await api(scope('/product-analysis/projection?' + p, ctx.companyId));
      if (token === generation && contextMatches(ctx)) {
        result.value = d;
        step.value = 3;
        requestId.value = uid();
      }
    } else {
      const d = await api(scope('/product-analysis/scenarios', ctx.companyId), {
        method: 'POST',
        context: ctx,
        body: {
          filters: props.filters,
          premises: premises.value,
          request_id: requestId.value,
          preview_hash: result.value.preview_hash,
        },
      });
      if (token === generation && contextMatches(ctx)) {
        emit('saved', d.id);
        reset();
      }
    }
  } catch (e) {
    if (token === generation) error.value = e.message;
  } finally {
    if (token === generation) busy.value = false;
  }
}
</script>
<template>
  <form class="panel projection" @submit.prevent="next">
    <h3>Projeção de preço e margem</h3>
    <p>
      Etapa {{ step }} de 3 · {{ ['Produto e referência', 'Premissas do cenário', 'Conferência'][step - 1] }}
    </p>
    <div v-if="step === 1" class="form-grid">
      <Picker v-model="products" single kind="products" label="Produto" :filters="filters" /><Picker
        v-model="suppliers"
        single
        kind="suppliers"
        label="Fornecedor de reposição (opcional)"
        :filters="{ ...filters, products: products.map((x) => x.id) }"
      />
      <label>Competência projetada<CompetenceInput v-model="form.target" required /></label>
      <label
        >Custo de reposição por unidade (R$)<input
          v-model="form.unit_cost"
          type="number"
          min="0"
          step="any"
          placeholder="Última compra líquida"
      /></label>
      <label
        >Preço de referência por unidade (R$)<input
          v-model="form.current_price"
          type="number"
          min="0.00000001"
          step="any"
          placeholder="Preço médio do período"
      /></label>
      <label
        >Margem-alvo por unidade (R$)<input
          v-model="form.target_margin"
          type="number"
          min="0"
          step="any"
          placeholder="Margem histórica"
      /></label>
    </div>
    <div v-if="step === 2">
      <div class="form-grid">
        <label
          >Regime projetado<select v-model="form.regime">
            <option value="regular">Regime regular</option>
            <option value="das">Simples com IBS/CBS no DAS</option>
            <option value="simples_regular">Simples com IBS/CBS no regime regular</option>
          </select></label
        >
        <label v-for="[k, name] in percentages" :key="k"
          >{{ name }} (%)<input type="number" step="any" min="0" max="100" required v-model="form[k]"
        /></label>
        <label
          v-for="[k, name] in [
            ['basis', 'Base das despesas'],
            ['commission_basis', 'Base da comissão'],
          ]"
          :key="k"
          >{{ name
          }}<select v-model="form[k]">
            <option value="operation">Valor da operação</option>
            <option value="total">Total ao cliente</option>
          </select></label
        >
      </div>
      <p>
        ¹ No regime regular, informe o percentual aproveitável do IBS/CBS projetado. No DAS, informe o crédito
        equivalente sobre a operação. Preencha com zero os componentes que não se aplicam.
      </p>
    </div>
    <div v-if="step === 3 && result">
      <p>{{ result.note }}</p>
      <TableView :rows="result.rows" :labels="labels" />
      <p>
        Impacto de manter o preço sobre a margem, ao volume histórico
        <strong>{{ renderValue('impact_cents', result.impact_cents) }}</strong>
      </p>
    </div>
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <footer class="actions">
      <button class="button" type="button" @click="reset">Cancelar</button
      ><button
        v-if="step > 1"
        class="button"
        type="button"
        :disabled="busy"
        @click="
          step--;
          error = '';
        "
      >
        Voltar
      </button>
      <button v-if="step < 3 || can(routine, 'create')" class="button primary" :disabled="busy">
        {{ step === 3 ? 'Concluir e salvar' : step === 2 ? 'Calcular' : 'Avançar' }}
      </button>
    </footer>
  </form>
</template>
<style scoped>
.projection {
  padding: 1rem;
}
.projection footer {
  margin-top: 1rem;
}
</style>
