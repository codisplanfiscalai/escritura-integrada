import { computed, ref, watch } from 'vue';
import { state } from './workspace';
import { suggestedDateRange } from './context-preferences';

export const workspacePeriod = computed(() => {
  const { start, end } = suggestedDateRange(state.period.slice(0, 4), state.contextPreferences.month);
  return { start: start.slice(0, 7), end: end.slice(0, 7) };
});

function emptySelection() {
  return { customPeriod: null, products: [], suppliers: [], stores: [] };
}

export const selection = ref(emptySelection());
export const scenario = ref('');
export const movementSide = ref('');
const companyKey = computed(() => [state.session?.user?.id, state.companyId].join('/'));
const year = computed(() => state.period.slice(0, 4));
// F8 publishes a new preferences object after a successful application, even for the same month.
export const contextSources = [companyKey, year, () => state.contextPreferences];
watch(
  contextSources,
  ([company], [previousCompany]) => {
    selection.value =
      company === previousCompany ? { ...selection.value, customPeriod: null } : emptySelection();
    scenario.value = '';
    movementSide.value = '';
  },
  { flush: 'sync' },
);

export const periodLabel = (value) => value?.split('-').reverse().join('/') || '';
export function rangeLabel({ start, end }) {
  return start === end ? periodLabel(start) : periodLabel(start) + ' a ' + periodLabel(end);
}
export function apiFilters(value) {
  return {
    ...(value.customPeriod || workspacePeriod.value),
    store: value.stores[0]?.id || '',
    products: value.products.map((x) => x.id),
    suppliers: value.suppliers.map((x) => x.id),
  };
}
