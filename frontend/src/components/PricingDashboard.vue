<script setup>
import { computed, ref } from 'vue';
import Icon from './Icon.vue';
import EmptyState from './EmptyState.vue';
import { renderValue } from '../lib/product-analysis';
const percent = new Intl.NumberFormat('pt-BR', { style: 'percent', maximumFractionDigits: 2 });
import { periodLabel } from '../lib/product-analysis-context';

const props = defineProps({ data: { type: Object, required: true } });
defineEmits(['product']);
const series = [
  { key: 'purchase_cents', label: 'Compras líquidas', color: 'blue', icon: 'basket' },
  { key: 'sales_cents', label: 'Vendas após devoluções', color: 'teal', icon: 'out' },
];
const metrics = computed(() => {
  const sum = props.data.summary || {};
  const margin = sum.margin_cents,
    sales = sum.sales_cents;
  return [
    ...series,
    { key: 'margin_cents', label: 'Margem de contribuição', color: 'amber', icon: 'finance' },
  ]
    .map((metric) => ({ ...metric, value: renderValue(metric.key, sum[metric.key]) }))
    .concat({
      key: 'percent',
      label: 'Margem sobre vendas',
      value: margin != null && sales > 0 ? percent.format(margin / sales) : '—',
      color: 'blue',
      icon: 'percent',
    });
});
const months = computed(() => props.data.monthly || []);
const includeEmpty = ref(false);
const observed = computed(() => months.value.filter((row) => series.some((s) => row[s.key] != null)));
const visibleMonths = computed(() => (includeEmpty.value ? months.value : observed.value));
const monthMax = computed(() =>
  Math.max(1, ...months.value.flatMap((row) => series.map((s) => Math.abs(row[s.key] || 0)))),
);
const ranked = computed(() => props.data.top_sales || []);
const rankMax = computed(() => Math.max(1, ...ranked.value.map((r) => Math.abs(r.sales_cents))));
const width = (amount, max) => ({ width: (100 * Math.abs(amount || 0)) / max + '%' });
</script>
<template>
  <div class="metrics-grid">
    <article v-for="m in metrics" :key="m.key" class="metric-card">
      <div class="metric-top">
        <span>{{ m.label }}</span
        ><span class="metric-icon" :class="m.color"><Icon :name="m.icon" /></span>
      </div>
      <strong>{{ m.value }}</strong>
    </article>
  </div>
  <div class="charts">
    <article class="panel">
      <header class="panel-heading">
        <div>
          <h2>Compras e vendas</h2>
          <p>Valor por competência</p>
        </div>
      </header>
      <template v-if="observed.length">
        <div class="legend">
          <span v-for="s in series" :key="s.key"><i :class="s.color" />{{ s.label }}</span>
        </div>
        <div class="month-list">
          <div v-for="m in visibleMonths" :key="m.period" class="month">
            <strong>{{ periodLabel(m.period) }}</strong>
            <div v-if="series.some((s) => m[s.key] != null)" class="pairs">
              <div v-for="s in series" :key="s.key" class="bar-line" :aria-label="s.label">
                <div class="track">
                  <i :class="[s.color, { negative: m[s.key] < 0 }]" :style="width(m[s.key], monthMax)" />
                </div>
                <span>{{ renderValue(s.key, m[s.key]) }}</span>
              </div>
            </div>
            <small v-else>{{ m.coverage }}</small>
          </div>
        </div>
        <button
          v-if="observed.length < months.length"
          class="text-button month-toggle"
          @click="includeEmpty = !includeEmpty"
        >
          {{
            includeEmpty
              ? 'Ocultar competências sem movimento'
              : 'Exibir todas as competências (' + months.length + ')'
          }}
        </button>
      </template>
      <EmptyState
        v-else
        icon="periods"
        title="Sem compras ou vendas no período"
        text="Confira o intervalo selecionado e a escrituração da empresa."
      />
    </article>
    <article class="panel">
      <header class="panel-heading">
        <div>
          <h2>Produtos por receita</h2>
          <p>Até cinco produtos com maior valor de vendas no período</p>
        </div>
      </header>
      <ul v-if="ranked.length" class="ranking">
        <li v-for="row in ranked" :key="row.sku">
          <div>
            <button class="text-button" @click="$emit('product', row)">{{ row.name }}</button
            ><strong>{{ renderValue('sales_cents', row.sales_cents) }}</strong>
          </div>
          <div class="track">
            <i
              class="teal"
              :class="{ negative: row.sales_cents < 0 }"
              :style="width(row.sales_cents, rankMax)"
            />
          </div>
        </li>
      </ul>
      <EmptyState
        v-else
        icon="reports"
        title="Nenhuma venda identificada"
        text="Os produtos aparecem após a escrituração das vendas desse período."
      />
    </article>
  </div>
</template>
<style scoped>
.charts {
  display: grid;
  grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr);
  gap: 16px;
  margin-bottom: 16px;
}
.legend,
.legend span,
.bar-line,
.month,
.ranking li > div:first-child {
  display: flex;
  align-items: center;
  gap: 8px;
}
.legend {
  padding: 10px 16px 0;
  gap: 18px;
  font-size: 12px;
  color: var(--muted);
  flex-wrap: wrap;
}
.legend i {
  width: 9px;
  height: 9px;
  border-radius: 2px;
}
.legend .blue,
.track .blue {
  background: #426cb3;
}
.legend .teal,
.track .teal {
  background: #37837b;
}
.track .negative {
  background: repeating-linear-gradient(135deg, #a54838 0 3px, #d7a29a 3px 5px);
}
.month-toggle {
  margin: 0 16px 12px;
}
.month-list {
  max-height: 270px;
  overflow: auto;
  padding: 4px 16px 12px;
}
.month {
  padding: 9px 0;
  border-bottom: 1px solid var(--line);
}
.month:last-child {
  border-bottom: 0;
}
.month > strong {
  font-size: 12px;
  min-width: 56px;
}
.month small {
  color: var(--muted);
}
.pairs {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 3px;
}
.track {
  flex: 1;
  background: var(--bg);
  height: 6px;
  overflow: hidden;
  border-radius: 2px;
}
.track i {
  display: block;
  height: 100%;
}
.bar-line span,
.ranking strong {
  font-variant-numeric: tabular-nums;
  font-size: 12px;
}
.bar-line span {
  min-width: 82px;
  text-align: right;
}
.ranking {
  list-style: none;
  padding: 4px 16px 14px;
  margin: 0;
}
.ranking li {
  padding: 9px 0;
}
.ranking li > div:first-child {
  justify-content: space-between;
  margin-bottom: 4px;
}
.ranking button {
  text-align: left;
}
.ranking strong {
  white-space: nowrap;
}
@media (max-width: 900px) {
  .charts {
    grid-template-columns: 1fr;
  }
}
</style>
