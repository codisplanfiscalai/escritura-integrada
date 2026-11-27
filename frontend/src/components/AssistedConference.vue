<script setup>
import { computed, ref } from 'vue';
import AssistedStatus from './AssistedStatus.vue';
import Icon from './Icon.vue';
import { directionLabel, directions, documentLabel, formatBook, originLabel, statuses, value } from '../lib/assisted-presentation';

const props = defineProps({ data: Object, loading: Boolean, error: String, selected: String });
const emit = defineEmits(['inspect']);
const query = defineModel('query', { type: String });
const status = defineModel('status', { type: String });
const direction = defineModel('direction', { type: String });
const page = defineModel('page', { type: Number });
const detailed = ref(false);
const results = ref(null), heading = ref(null);
const number = new Intl.NumberFormat('pt-BR');
const pages = computed(() => Math.max(1, Math.ceil(props.data.count / 50)));
function clearFilters() {
  query.value = '';
  status.value = '';
  direction.value = '';
}
function scrollPosition() {
  return {
    workspace: results.value?.closest('.main-content')?.scrollTop,
    list: results.value?.querySelector('.rtc-grid')?.scrollTop,
  };
}
function focusDocument(key, position) {
  const button = [...(results.value?.querySelectorAll('button[data-doc]') || [])].find(node => node.dataset.doc === key);
  const workspace = results.value?.closest('.main-content');
  const list = results.value?.querySelector('.rtc-grid');
  if (position?.workspace != null && workspace) workspace.scrollTop = position.workspace;
  if (position?.list != null && list) list.scrollTop = position.list;
  (button || heading.value)?.focus();

}
defineExpose({ focusDocument, scrollPosition });
</script>

<template>
  <section ref="results" class="panel rtc-results" aria-labelledby="rtc-documents" :aria-busy="loading">
    <div class="rtc-results-toolbar">
      <div class="rtc-panel-heading">
        <h2 id="rtc-documents" ref="heading" tabindex="-1">Conferência por documento</h2>
        <button class="text-button" type="button" :aria-pressed="detailed" @click="detailed = !detailed">
          {{ detailed ? 'Tabela compacta' : 'Tabela detalhada' }}
        </button>
      </div>
      <div class="rtc-document-filters">
        <label>Documento<input type="search" v-model="query" maxlength="120" placeholder="Número ou chave" /></label>
        <label>Situação da conferência
          <select v-model="status" aria-label="Situação da conferência">
            <option value="">Todas</option>
            <option v-for="s in statuses" :key="s">{{ s }}</option>
          </select>
        </label>
        <label>Direção
          <select v-model="direction" aria-label="Direção">
            <option value="">Todas</option>
            <option v-for="item in directions" :key="item.id" :value="item.id">{{ item.label }}</option>
          </select>
        </label>
        <button v-if="query || status || direction" type="button" class="button small" @click="clearFilters">Limpar filtros</button>
      </div>
    </div>
    <div class="table-scroll rtc-grid" :class="{ 'rtc-grid-detailed': detailed }" tabindex="0" role="region" aria-label="Valores fiscais por documento">
      <table>
        <thead>
          <tr>
            <th :rowspan="detailed ? 2 : 1" scope="col">Documento</th>
            <th :rowspan="detailed ? 2 : 1" scope="col">Direção</th>
            <template v-if="detailed">
              <th colspan="4" scope="colgroup" class="rtc-tax-group">CBS</th>
              <th colspan="2" scope="colgroup" class="rtc-tax-group">IBS</th>
              <th rowspan="2" scope="col">Escrituração</th>
            </template>
            <template v-else>
              <th scope="col" class="right">CBS XML</th>
              <th scope="col" class="right">IBS XML</th>
            </template>
            <th :rowspan="detailed ? 2 : 1" scope="col">Conferência</th>
          </tr>
          <tr v-if="detailed">
            <th scope="col" class="right">XML</th><th scope="col" class="right">Cálculo local</th>
            <th scope="col" class="right">Débito no retorno</th><th scope="col" class="right">Crédito apurado</th>
            <th scope="col" class="right">XML</th><th scope="col" class="right">Cálculo local</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in data.rows" :key="row.doc">
            <td :class="{ 'rtc-selected-document': selected === row.doc }">
              <button type="button" class="text-button" :data-doc="row.doc" :title="'Abrir detalhe · ' + row.doc"
                :aria-expanded="selected === row.doc" @click="emit('inspect', row)">{{ documentLabel(row) }}</button>
              <small v-if="originLabel(row)" class="rtc-document-origin">{{ originLabel(row) }}</small>
            </td>
            <td>{{ directionLabel(row.direction) }}</td>
            <td class="money right">{{ value(row.xml_cbs) }}</td>
            <template v-if="detailed">
              <td class="money right">{{ value(row.estimated_cbs) }}</td>
              <td class="money right">{{ value(row.debit) }}</td>
              <td class="money right">{{ value(row.credit) }}</td>
            </template>
            <td class="money right">{{ value(row.xml_ibs) }}</td>
            <template v-if="detailed">
              <td class="money right">{{ value(row.estimated_ibs) }}</td>
              <td>{{ row.books?.map(formatBook).join(', ') || '—' }}</td>
            </template>
            <td><AssistedStatus :status="row.status" /></td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="!data.rows.length" class="rtc-empty" role="status">
      <Icon :name="loading ? 'loading' : 'search'" :size="18"/>
      {{ loading ? 'Consultando documentos…' : error ? 'A consulta falhou.' : 'Nenhum documento para os filtros selecionados.' }}
    </div>
    <div class="table-footer rtc-footer">
      <span v-if="!error">{{ number.format(data.count) }} {{ data.count === 1 ? 'registro' : 'registros' }}</span>
      <div class="actions" aria-label="Paginação de documentos">
        <button type="button" class="button small" :disabled="page <= 1 || loading" @click="page--"><Icon name="left" :size="13"/> Anterior</button>
        <span class="nowrap">Página {{ page }} de {{ pages }}</span>
        <button type="button" class="button small" :disabled="page >= pages || loading" @click="page++">Próxima <Icon name="right" :size="13"/></button>
      </div>
    </div>
  </section>
</template>
