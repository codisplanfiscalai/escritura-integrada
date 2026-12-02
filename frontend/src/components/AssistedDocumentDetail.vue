<script setup>
import { computed, nextTick, ref, watch } from 'vue';
import AssistedStatus from './AssistedStatus.vue';
import Icon from './Icon.vue';
import DocumentPreview from './DocumentPreview.vue';
import { auxiliaryLabel } from '../lib/document-preview';
import {
  compareCbs, dateTime, directionLabel, documentLabel, formatBook, originLabel, tone, value,
} from '../lib/assisted-presentation';

const props = defineProps({ row: Object, history: Array, error: String, companyId: Number, env: String, exportAllowed: Boolean });
const emit = defineEmits(['close']);
const title = ref(null), preview = ref(false), openButton = ref(null);
const originals = computed(() => new Map((props.history || []).filter(item =>
  item.kind === 'xml' && ['emitido','recebido'].includes(item.role)).map(item => [item.hash,item])));
const model = computed(() => String((originals.value.get(props.row.xml_hash) || originals.value.values().next().value)?.data?.model || '').replace('-', '').toUpperCase());
const previewUrl = computed(() => '/api/companies/' + props.companyId + '/assisted/document-auxiliary?' +
  new URLSearchParams({env: props.env, doc: props.row.doc}));
async function togglePreview(open) {
  preview.value = open;
  if (!open) { await nextTick(); openButton.value?.focus(); }
}
watch(previewUrl, () => { preview.value = false; });
const comparison = computed(() => compareCbs(props.row));
const returned = computed(() => comparison.value ? value(comparison.value.returned)
  : props.row.debit == null && props.row.credit == null ? 'Sem retorno comparável' : 'Não comparado');
const delta = computed(() => {
  const number = comparison.value?.delta;
  return number > 0 ? '+' + value(number) : value(number);
});
function historyLabel(item) {
  if (item.kind === 'xml') return (item.role === 'cancelamento' ? 'Cancelamento' : 'XML original') + ' · ' + item.origin;
  if (item.origin === 'API RFB') return 'Retorno oficial · CBS';
  if (item.origin === 'API CGIBS') return 'Retorno oficial · IBS';
  return item.role + ' · ' + item.origin;
}
function focus() {
  title.value?.focus();
}
defineExpose({ focus });
</script>

<template>
  <aside class="panel rtc-document-detail" aria-labelledby="rtc-document-detail-title">
    <button class="button small rtc-return-to-list" type="button" @click="emit('close')"><Icon name="left" :size="15"/> Voltar à lista</button>
    <div class="rtc-panel-heading">
      <h2 id="rtc-document-detail-title" ref="title" tabindex="-1">Documento {{ documentLabel(row) }}</h2>
      <button class="icon-button" type="button" aria-label="Fechar detalhe" @click="emit('close')"><Icon name="close" /></button>
    </div>
    <p class="rtc-note">{{ [directionLabel(row.direction), originLabel(row)].filter(Boolean).join(' · ') }}</p>
    <p class="rtc-detail-key mono">{{ row.doc }}</p>
    <AssistedStatus :status="row.status" />

    <section v-if="exportAllowed && history" class="rtc-detail-section">
      <button v-if="originals.size && !preview" ref="openButton" type="button"
        class="button small outline" @click="togglePreview(true)">Visualizar documento</button>
      <p v-else-if="!originals.size" class="rtc-note">Prévia indisponível: nenhum XML completo neste recorte.</p>
      <p v-if="row.xml_variants" class="rtc-note">Os valores declarados diferem entre as cópias. A conferência usa o XML de referência identificado no histórico.</p>
      <DocumentPreview v-if="preview && originals.size" :url="previewUrl"
        :title="auxiliaryLabel(model)" :model="model" :subtitle="'Prévia da Apuração Assistida'"
        @close="togglePreview(false)" />
    </section>

    <section class="rtc-detail-section">
      <h3>Comparação dos valores</h3>
      <div class="table-scroll" tabindex="0" role="region" aria-label="Comparação de CBS e IBS">
        <table class="rtc-comparison">
          <thead><tr><th scope="col">Tributo</th><th scope="col">XML original</th><th scope="col">Cálculo local</th><th scope="col">Retorno comparável</th></tr></thead>
          <tbody>
            <tr><th scope="row">CBS</th><td class="money">{{ value(row.xml_cbs) }}</td><td class="money">{{ value(row.estimated_cbs) }}</td><td>{{ returned }}</td></tr>
            <tr><th scope="row">IBS</th><td class="money">{{ value(row.xml_ibs) }}</td><td class="money">{{ value(row.estimated_ibs) }}</td><td>Não comparado</td></tr>
          </tbody>
        </table>
      </div>
      <div v-if="comparison" class="rtc-delta" :data-tone="tone(row.status)">
        <span>Diferença de CBS · retorno menos XML</span><strong class="money">{{ delta }}</strong>
      </div>
      <div class="rtc-book"><span>Escrituração</span><strong>{{ row.books?.map(formatBook).join(', ') || 'Sem registro vinculado' }}</strong></div>
    </section>

    <section class="rtc-detail-section">
      <h3>Histórico do documento</h3>
      <p v-if="error" class="message error" role="alert">{{ error }}</p>
      <p v-else-if="!history" class="rtc-note" role="status">Consultando histórico…</p>
      <p v-else-if="!history.length" class="rtc-note">Nenhuma evidência disponível.</p>
      <ol v-else class="rtc-history">
        <li v-for="(item, index) in history" :key="index">
          <div class="rtc-panel-heading">
            <div>
              <strong>{{ historyLabel(item) }} · {{ item.period }} <span v-if="item.hash === row.xml_hash && item.kind === 'xml'" class="badge">XML de referência</span></strong>
              <small>{{ dateTime(item.acquired) }} · {{ item.ticket || 'XML documental' }}</small>
            </div>
            <a v-if="exportAllowed" class="text-button"
              :href="'/api/companies/' + companyId + '/assisted/files/' + item.id + '/original'" download>Baixar original</a>
          </div>
          <details v-if="Object.keys(item.data || {}).length">
            <summary>Campos da evidência</summary>
            <dl class="rtc-evidence-data">
              <template v-for="(field, label) in item.data" :key="label"><dt>{{ label }}</dt><dd>{{ typeof field === 'number' ? value(field) : (field ?? '—') }}</dd></template>
            </dl>
          </details>
        </li>
      </ol>
    </section>
  </aside>
</template>
