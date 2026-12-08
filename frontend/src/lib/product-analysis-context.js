import { computed, ref, watch } from 'vue';
import { state } from './workspace';
import { suggestedDateRange } from './context-preferences';

function defaults() {
  const dates = suggestedDateRange(state.period.slice(0, 4), state.contextPreferences?.month);
  return {
    start: dates.start.slice(0, 7),
    end: dates.end.slice(0, 7),
    products: [],
    suppliers: [],
    stores: [],
  };
}

// All native pricing and inventory tabs use the same applied selection for the active company.
export const selection = ref(defaults());
export const scenario = ref('');
export const movementSide = ref('');
export const contextKey = computed(() =>
  [state.session?.user?.id, state.companyId, state.period.slice(0, 4), state.contextPreferences?.month].join(
    '/',
  ),
);
watch(
  contextKey,
  () => {
    selection.value = defaults();
    scenario.value = '';
    movementSide.value = '';
  },
  { flush: 'sync' },
);

export const periodLabel = (value) => value?.split('-').reverse().join('/') || '';
export function apiFilters(value) {
  return {
    start: value.start,
    end: value.end,
    store: value.stores[0]?.id || '',
    products: value.products.map((x) => x.id),
    suppliers: value.suppliers.map((x) => x.id),
  };
}
