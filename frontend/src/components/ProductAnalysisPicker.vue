<script setup>
import { ref, watch, onUnmounted } from 'vue';
import { api, scope, state } from '../lib/workspace';
import { query } from '../lib/product-analysis';
const props = defineProps({
  kind: String,
  label: String,
  filters: Object,
  modelValue: { type: Array, default: () => [] },
  single: Boolean,
});
const emit = defineEmits(['update:modelValue']);
const needle = ref(''),
  open = ref(false),
  items = ref([]),
  page = ref(1),
  count = ref(0),
  error = ref(''),
  busy = ref(false);
let serial = 0,
  timer;
function load() {
  const id = ++serial;
  clearTimeout(timer);
  items.value = [];
  count.value = 0;
  busy.value = open.value;
  if (!open.value) return;
  timer = setTimeout(async () => {
    try {
      const p = query({
        ...props.filters,
        products: [],
        suppliers: [],
        kind: props.kind,
        q: needle.value,
        page: page.value,
        size: 25,
      });
      const data = await api(scope('/product-analysis/options?' + p));
      if (id !== serial) return;
      items.value = data.rows;
      count.value = data.count;
      error.value = '';
    } catch (e) {
      if (id === serial) error.value = e.message;
    } finally {
      if (id === serial) busy.value = false;
    }
  }, 120);
}
watch(
  () => [
    needle.value,
    props.kind,
    state.companyId,
    props.filters.start,
    props.filters.end,
    props.filters.store,
  ],
  () => {
    page.value = 1;
    load();
  },
);
watch([open, page], load);
function toggle(item) {
  const old = props.modelValue;
  const exists = old.some((x) => x.id === item.id);
  emit(
    'update:modelValue',
    exists ? old.filter((x) => x.id !== item.id) : props.single ? [item] : [...old, item],
  );
  if (props.single) open.value = false;
}
onUnmounted(() => {
  serial++;
  clearTimeout(timer);
});
</script>
<template>
  <div class="pick">
    <span class="field-label">{{ label }}</span>
    <div class="actions">
      <button type="button" class="button small" @click="open = !open">
        {{ open ? 'Fechar pesquisa' : 'Pesquisar ' + label.toLowerCase() }}</button
      ><button
        v-for="v in modelValue"
        :key="v.id"
        type="button"
        class="button small"
        @click="toggle(v)"
        :title="'Remover ' + v.name"
      >
        {{ v.name }} ×
      </button>
    </div>
    <div v-if="open" class="panel search">
      <label>Nome, código ou documento<input v-model="needle" type="search" /></label>
      <p v-if="busy">Pesquisando…</p>
      <p v-if="error" class="message error">{{ error }}</p>
      <button
        v-for="x in items"
        :key="x.id"
        type="button"
        :aria-pressed="modelValue.some((v) => v.id === x.id)"
        class="choice"
        @click="toggle(x)"
      >
        <span>{{ modelValue.some((v) => v.id === x.id) ? '✓ ' : '' }}{{ x.name }}</span
        ><small>{{ x.detail }}</small>
      </button>
      <p v-if="!busy && !items.length && !error">Nenhum resultado.</p>
      <div v-if="count > 25" class="actions">
        <button type="button" :disabled="page <= 1" @click="page--">Anterior</button
        ><span>{{ page }} / {{ Math.ceil(count / 25) }}</span
        ><button type="button" :disabled="page * 25 >= count" @click="page++">Próxima</button>
      </div>
    </div>
  </div>
</template>
<style scoped>
.pick {
  min-width: 0;
  display: grid;
  gap: 5px;
}
.field-label {
  font-weight: 600;
}
.choice {
  display: flex;
  justify-content: space-between;
  text-align: left;
  gap: 8px;
  padding: 7px;
  width: 100%;
  background: white;
  border: 0;
  border-bottom: 1px solid var(--line);
}
.choice[aria-pressed='true'] {
  color: var(--primary);
  background: var(--bg);
}
.search {
  max-height: 260px;
  overflow: auto;
  padding: 10px;
}
.choice small {
  color: var(--muted);
}
</style>
