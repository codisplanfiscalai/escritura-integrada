<script setup>
import { computed, ref, watch, onMounted, onUnmounted } from 'vue';
import { api, scope, state } from '../lib/workspace';
import Icon from './Icon.vue';
import { query } from '../lib/product-analysis';
const props = defineProps({
  kind: String,
  label: String,
  filters: Object,
  modelValue: { type: Array, default: () => [] },
  single: Boolean,
});
const emit = defineEmits(['update:modelValue']);
const root = ref(null);
const validPeriod = computed(
  () => !!props.filters.start && !!props.filters.end && props.filters.start <= props.filters.end,
);
function closeOutside(event) {
  if (event.type === 'keyup' && event.key !== 'Tab') return;
  if (!root.value?.contains(event.target)) open.value = false;
}
onMounted(() => {
  document.addEventListener('click', closeOutside);
  document.addEventListener('keyup', closeOutside);
});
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
  error.value = '';
  busy.value = open.value && validPeriod.value;
  if (!busy.value) return;
  timer = setTimeout(async () => {
    try {
      const p = query({
        ...props.filters,
        products: props.kind === 'suppliers' ? props.filters.products : [],
        suppliers: props.kind === 'products' ? props.filters.suppliers : [],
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
    props.kind === 'products' ? props.filters.suppliers?.join() : props.filters.products?.join(),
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
  document.removeEventListener('click', closeOutside);
  document.removeEventListener('keyup', closeOutside);
  serial++;
  clearTimeout(timer);
});
</script>
<template>
  <div class="pick" ref="root">
    <label
      ><span>{{ label }}</span>
      <span class="search-field">
        <Icon name="search" :size="16" />
        <input
          type="search"
          :disabled="!validPeriod"
          :aria-label="label"
          v-model="needle"
          placeholder="Pesquisar por nome ou código"
          @focus="open = true"
          @click="open = true"
          @input="open = true"
        />
      </span>
    </label>
    <div v-if="modelValue.length" class="picked">
      <button
        v-for="v in modelValue"
        :key="v.id"
        type="button"
        class="badge neutral"
        @click="toggle(v)"
        :aria-label="'Remover ' + v.name"
      >
        {{ v.name }} <Icon name="close" :size="12" />
      </button>
    </div>
    <div v-if="open && validPeriod" class="panel search">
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
        ><small v-if="x.detail && x.detail !== x.name">{{ x.detail }}</small>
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
  align-self: start;
  align-content: start;
  gap: 5px;
}
.pick .search-field {
  width: 100%;
  max-width: none;
}
.pick .search-field input {
  min-width: 0;
  width: 100%;
}
.picked {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  max-height: 86px;
  overflow: auto;
}
.picked button {
  cursor: pointer;
}
.search p {
  padding: 4px 8px;
  margin: 0;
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
