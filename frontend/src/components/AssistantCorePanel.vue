<script setup>
import { onMounted, onUnmounted, ref } from 'vue';
import BaseModal from './BaseModal.vue';
import Icon from './Icon.vue';
import { api, company, state } from '../lib/workspace.js';

const emit = defineEmits(['close']);
const fixed = { cid: state.companyId, period: state.period, subject: state.session.user.id, module: state.module };
const active = () => fixed.cid === state.companyId && fixed.period === state.period &&
  fixed.subject === state.session?.user?.id && fixed.module === state.module && !state.contextBusy;
const canShow = () => !controller.signal.aborted && active();
const controller = new AbortController();
const route = `/companies/${fixed.cid}/assistant/v1`;
const options = { headers: { 'X-Assistant-Period': fixed.period }, signal: controller.signal };
const catalog = ref(null), result = ref(null), orientation = ref(null), busy = ref(false), error = ref('');
const topics = {
  xml_pending: 'Como tratar documentos que aguardam XML?',
  bookkeeping: 'Como revisar antes de escriturar?',
};

async function request(path, set) {
  if (busy.value || !canShow()) return;
  busy.value = true;
  error.value = '';
  try {
    const data = await api(route + path, options);
    if (canShow()) set(data);
  } catch (exc) {
    if (canShow()) error.value = exc.message || 'Não foi possível acessar o assistente.';
  } finally {
    if (canShow()) busy.value = false;
  }
}
function load() { return request('/catalog', value => { catalog.value = value; }); }
function run(action) {
  result.value = null; orientation.value = null;
  return request('/actions/' + action.id, value => { result.value = value; });
}
function learn(topic) {
  result.value = null; orientation.value = null;
  return request('/knowledge/' + topic, value => { orientation.value = value; });
}
onMounted(load);
onUnmounted(() => controller.abort());
</script>

<template>
  <BaseModal title="Assistente fiscal" :subtitle="`${company?.trade_name || company?.name || 'Empresa ativa'} · ${fixed.period}`" @close="emit('close')">
    <div class="assistant-panel" :aria-busy="busy">
      <p>Consulte o acervo local de NF-e da matriz. Nenhum XML, lançamento ou valor fiscal é enviado ao assistente central.</p>
      <p v-if="busy" role="status">Consultando o assistente…</p>
      <div v-if="error" class="message error" role="alert">{{ error }}</div>
      <template v-if="catalog">
        <p v-if="!catalog.actions.length && !catalog.topics.length" role="status">Nenhum recurso liberado para seu perfil nesta empresa.</p>
        <section v-if="catalog.actions.length" aria-label="Ações fiscais">
          <h3>Ações fiscais</h3>
          <div class="assistant-actions">
            <button v-for="action in catalog.actions" :key="action.id" type="button" class="button outline" :disabled="busy" @click="run(action)">
              <Icon name="documents" :size="17"/>{{ action.label }}
            </button>
          </div>
        </section>
        <section v-if="catalog.topics.length" aria-label="Orientação">
          <h3>Orientação</h3>
          <div class="assistant-actions">
            <button v-for="topic in catalog.topics" :key="topic" type="button" class="button outline" :disabled="busy" @click="learn(topic)">
              {{ topics[topic] }}
            </button>
          </div>
        </section>
      </template>
      <button v-else-if="error && !busy" type="button" class="button outline" @click="load">Tentar novamente</button>
      <div class="assistant-result" aria-live="polite">
        <section v-if="result">
          <h3>{{ result.external_write === false ? 'Prévia para conferência' : 'Pendências de XML' }}</h3>
          <dl>
            <div><dt>Resumos sem XML integral</dt><dd>{{ result.awaiting_xml }}</dd></div>
            <div><dt>XMLs com versões divergentes</dt><dd>{{ result.versions_pending_review }}</dd></div>
            <div v-if="result.external_write === false"><dt>XMLs completos para revisão</dt><dd>{{ result.eligible_for_review }}</dd></div>
          </dl>
          <p v-if="result.incomplete_coverage" class="message warning">Cobertura parcial: há metadados indisponíveis ou o limite de busca foi atingido. Confira também na tela de DF-e.</p>
          <p>Base: metadados do ambiente padrão da empresa; mês de emissão {{ result.period }}, não data de escrituração. Nada foi gravado, transmitido ou manifestado. Use a tela de DF-e para conferir os originais.</p>
        </section>
        <section v-if="orientation">
          <h3>Orientação do assistente</h3>
          <p class="assistant-answer">{{ orientation.answer }}</p>
          <ul v-if="orientation.sources.length">
            <li v-for="(source, i) in orientation.sources" :key="i">{{ source.title }} · {{ source.revision }}</li>
          </ul>
        </section>
      </div>
    </div>
    <template #footer><button class="button outline" type="button" @click="emit('close')">Fechar</button></template>
  </BaseModal>
</template>

<style scoped>
.assistant-panel { display:grid; gap:1rem; min-width:0; overflow-wrap:anywhere }
.assistant-panel h3 { font-size:1rem; margin:0 0 .45rem }
.assistant-panel p { margin:0 }
.assistant-actions { display:flex; flex-wrap:wrap; gap:.5rem }
.assistant-actions .button { justify-content:flex-start; white-space:normal; text-align:left }
.assistant-result dl { display:grid; gap:.35rem; margin:.65rem 0 }
.assistant-result dl div { display:flex; justify-content:space-between; gap:.5rem }
.assistant-result dd { margin:0; font-weight:600; font-variant-numeric:tabular-nums }
.assistant-result .message { margin:.65rem 0 }
.assistant-answer { white-space:pre-wrap }
</style>
