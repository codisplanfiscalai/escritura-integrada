<script setup>
import { computed, ref, watch, onUnmounted, onDeactivated, onActivated } from 'vue';
import { api, scope, state, can, captureContext, contextMatches, saveDownload } from '../lib/workspace';
import { uid, dateTime } from '../lib/format';
import { models, routine } from '../lib/product-analysis';
const props = defineProps({ modelsInArea: { type: Object, required: true } });
const emit = defineEmits(['preview']);
const jobs = ref([]),
  error = ref(''),
  busy = ref(false);
let seq = 0,
  timer,
  active = true;
const labels = { queued: 'Aguardando', running: 'Gerando', ready: 'Disponível', failed: 'Falhou' };
const allowed = computed(() => ['pdf', 'xlsx'].filter((f) => can(routine, f === 'pdf' ? 'print' : 'export')));
function url(f) {
  return scope('/product-analysis/exports/' + f);
}
async function refresh() {
  clearTimeout(timer);
  const ticket = ++seq;
  if (!active || !state.companyId) return;
  try {
    const result = await Promise.all(allowed.value.map((f) => api(url(f))));
    if (ticket !== seq) return;
    jobs.value = result
      .flat()
      .filter((job) => job.kind in props.modelsInArea)
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
    error.value = '';
    if (jobs.value.some((j) => ['queued', 'running'].includes(j.status))) timer = setTimeout(refresh, 3000);
  } catch (e) {
    if (ticket === seq) error.value = e.message;
  }
}
async function enqueue(kind, format, filters) {
  if (busy.value) return;
  const ctx = captureContext();
  busy.value = true;
  error.value = '';
  try {
    await api(url(format), { method: 'POST', context: ctx, body: { id: uid(), kind, filters } });
    if (contextMatches(ctx)) await refresh();
  } catch (e) {
    if (contextMatches(ctx)) error.value = e.message;
  } finally {
    busy.value = false;
  }
}
async function open(job) {
  const path = url(job.format) + '/' + job.id + '/file';
  const ctx = captureContext();
  if (job.format === 'pdf') {
    emit('preview', '/api' + path);
    return;
  }
  try {
    const blob = await api(path, { responseType: 'blob' });
    if (contextMatches(ctx)) saveDownload(blob, job.filename);
  } catch (e) {
    if (contextMatches(ctx)) error.value = e.message;
  }
}
watch(
  () => [state.companyId, allowed.value.join()],
  () => {
    jobs.value = [];
    error.value = '';
    refresh();
  },
  { immediate: true },
);
function stop() {
  active = false;
  seq++;
  clearTimeout(timer);
}
onUnmounted(stop);
onDeactivated(stop);
onActivated(() => {
  active = true;
  refresh();
});
defineExpose({ enqueue });
</script>
<template>
  <section v-if="jobs.length || error || busy" class="panel export-jobs">
    <h3>Exportações em segundo plano</h3>
    <p v-if="busy">Solicitando relatório…</p>
    <p v-if="error" class="message error">
      {{ error }} <button class="text-button" @click="refresh">Atualizar</button>
    </p>
    <div v-for="job in jobs" :key="job.id" class="actions">
      <strong>{{ models[job.kind] }} · {{ job.format.toUpperCase() }}</strong
      ><span>{{ dateTime(job.created_at) }} · {{ labels[job.status] }}</span
      ><span v-if="job.message">{{ job.message }}</span
      ><button v-if="job.status === 'ready'" class="button small" @click="open(job)">
        {{ job.format === 'pdf' ? 'Abrir PDF' : 'Baixar Excel' }}
      </button>
    </div>
  </section>
</template>
<style scoped>
.export-jobs {
  padding: 1rem;
  margin: 1rem 0;
}
.actions {
  padding: 0.4rem 0;
  flex-wrap: wrap;
}
</style>
