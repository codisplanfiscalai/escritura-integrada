<script setup>
import { computed } from 'vue';
import AssistedStatus from './AssistedStatus.vue';
import Icon from './Icon.vue';
import {can} from '../lib/workspace';
import {
  chartStatuses, directions, directionLabel, difference, documentLabel, matching, originLabel,
  returnValue, tone, value, waiting,
} from '../lib/assisted-presentation';

const props = defineProps({ data: Object });
const emit = defineEmits(['filter', 'inspect', 'history','imports']);
const number = new Intl.NumberFormat('pt-BR');
const totals = computed(() => props.data.totals);
const distribution = computed(() => props.data.distribution || []);
const priorities = computed(() => props.data.priorities || []);
function count(status) {
  return distribution.value.reduce((sum, item) => sum + (item.status === status ? item.count : 0), 0);
}
const hasComparison = computed(() => count(difference) + count(matching) > 0);
const cards = computed(() => [
  { label: 'Documentos e referências', metric: totals.value.documents, hint: 'No recorte selecionado', action: 'Ver todos' },
  { label: waiting, status: waiting, metric: count(waiting), hint: 'Sem retorno comparável', action: 'Abrir pendências' },
  { label: 'Divergências de CBS', status: difference, metric: hasComparison.value ? count(difference) : null,
    hint: hasComparison.value ? 'Diferença entre XML e retorno' : 'Sem base comparável', action: 'Ver divergências' },
  { label: matching, status: matching, metric: hasComparison.value ? count(matching) : null,
    hint: hasComparison.value ? 'CBS igual no XML e no retorno' : 'Sem base comparável', action: 'Ver coincidências' },
]);
const bars = computed(() => directions.map(direction => {
  const segments = chartStatuses.flatMap(status => {
    const item = distribution.value.find(row => (row.direction || 'indefinido') === direction.id && row.status === status);
    return item ? [item] : [];
  });
  return { ...direction, segments, total: segments.reduce((sum, item) => sum + item.count, 0) };
}).filter(row => row.id !== 'indefinido' || row.total));
const scale = computed(() => Math.max(1, ...bars.value.map(row => row.total)));
const legend = computed(() => chartStatuses.filter(status => count(status) > 0));
const returns = [
  ['Saldo devedor observado', 'due', 'debit_returns'], ['Crédito apropriado', 'appropriated', 'credit_returns'],
  ['Pagamentos · principal', 'payments', 'payment_returns'], ['RAD como adquirente', 'collections', 'collection_returns'],
  ['IBS · movimentação em aberto', 'ibs_change', 'ibs_returns'],
];
</script>

<template>
  <section class="rtc-cards" aria-label="Indicadores da conferência">
    <article v-for="card in cards" :key="card.label" class="panel rtc-card" :data-tone="tone(card.status)">
      <h2>{{ card.label }}</h2>
      <div class="rtc-card-value"><strong>{{ card.metric == null ? '—' : number.format(card.metric) }}</strong><small>{{ card.hint }}</small></div>
      <button class="text-button" type="button" @click="emit('filter', '', card.status || '')">{{ card.action }} <Icon name="arrow" :size="14" /></button>
    </article>
  </section>

  <div class="rtc-overview-pair">
    <section class="panel rtc-overview-panel">
      <h2><Icon name="reports" :size="17" /> Conferência por direção</h2>
      <p class="rtc-note">Contagens do recorte completo.</p>
      <div v-for="bar in bars" :key="bar.id" class="rtc-bar-row">
        <div class="rtc-bar-heading"><strong>{{ bar.label }}</strong><span>{{ number.format(bar.total) }}</span></div>
        <div class="rtc-bar">
          <button v-for="segment in bar.segments" :key="segment.status" type="button"
            :data-tone="tone(segment.status)" :style="{ width: (segment.count / scale * 100) + '%' }"
            :aria-label="bar.label + ' · ' + segment.status + ' · ' + number.format(segment.count)"
            :title="segment.status + ' · ' + number.format(segment.count)"
            @click="emit('filter', bar.id, segment.status)">
            <span v-if="segment.count / scale >= 0.08">{{ number.format(segment.count) }}</span>
          </button>
        </div>
      </div>
      <div v-if="legend.length" class="rtc-legend" aria-label="Situações da conferência">
        <button v-for="item in legend" :key="item" type="button" class="text-button"
          :data-tone="tone(item)" @click="emit('filter', '', item)">
          <span class="dot" />{{ item }}
        </button>
      </div>
    </section>

    <section class="panel rtc-overview-panel">
      <h2><Icon name="checks" :size="17" /> Prioridades de conferência</h2>
      <p class="rtc-note">Divergências primeiro, seguidas de documentos aguardando CBS.</p>
      <ul v-if="priorities.length" class="rtc-priorities">
        <li v-for="item in priorities" :key="item.doc">
          <div>
            <button type="button" class="text-button" :title="item.doc" @click="emit('inspect', item)">{{ documentLabel(item) }}</button>
            <small>{{ [directionLabel(item.direction), originLabel(item)].filter(Boolean).join(' · ') }}</small>
          </div>
          <AssistedStatus :status="item.status" />
        </li>
      </ul>
      <p v-else class="rtc-note rtc-no-priorities">Nenhuma posição prioritária neste recorte.</p>
      <button type="button" class="text-button" @click="emit('filter', '', '')">Abrir conferência <Icon name="arrow" :size="14" /></button>
    </section>
  </div>

  <div class="rtc-overview-pair rtc-financial-pair">
    <section class="panel rtc-overview-panel">
      <h2>Valores dos XMLs pendentes</h2>
      <p class="rtc-note">Destaques no documento fora da escrituração. Esses valores não representam saldo a pagar.</p>
      <table class="rtc-xml-values">
        <thead><tr><th scope="col">Tributo</th><th scope="col" class="right">Recebidas</th><th scope="col" class="right">Emitidas</th></tr></thead>
        <tbody>
          <tr><th scope="row">CBS</th><td class="money right">{{ value(totals.xml_received) }}</td><td class="money right">{{ value(totals.xml_issued) }}</td></tr>
          <tr><th scope="row">IBS</th><td class="money right">{{ value(totals.ibs_received) }}</td><td class="money right">{{ value(totals.ibs_issued) }}</td></tr>
        </tbody>
      </table>
    </section>
    <section class="panel rtc-overview-panel">
      <div class="rtc-panel-heading">
        <h2>Retornos oficiais e extratos</h2>
        <button class="text-button" type="button" @click="emit('history')">Histórico de consultas <Icon name="arrow" :size="14" /></button>
      </div>
      <p class="rtc-note">Indicadores dos retornos incluídos no recorte.</p>
      <dl class="rtc-return-values">
        <div v-for="[label, field, evidence] in returns" :key="field">
          <dt>{{ label }}</dt><dd>{{ returnValue(totals[field], totals[evidence] > 0 || (field === 'ibs_change' && data.ibs_pending?.length)) }}</dd>
        </div>
      </dl>
    </section>
  </div>
  <p class="rtc-note rtc-legend-note">— valor ausente ou indisponível · R$ 0,00 valor informado como zero · Sem retorno: sem evidência para o indicador.</p>
</template>
