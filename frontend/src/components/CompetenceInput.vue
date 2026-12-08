<script setup>
import { ref, watch } from 'vue';
const props = defineProps({ modelValue: String });
const emit = defineEmits(['update:modelValue']);
const display = ref('');
watch(
  () => props.modelValue,
  (value) => {
    if (value) display.value = value.split('-').reverse().join('/');
    else if (/^\d{2}\/\d{4}$/.test(display.value)) display.value = '';
  },
  { immediate: true },
);
function input(event) {
  const digits = event.target.value.replace(/\D/g, '').slice(0, 6);
  display.value = digits.length > 2 ? digits.slice(0, 2) + '/' + digits.slice(2) : digits;
  event.target.value = display.value;
  const [month, year] = display.value.split('/');
  emit(
    'update:modelValue',
    /^(0[1-9]|1[0-2])$/.test(month) && /^\d{4}$/.test(year || '') ? year + '-' + month : '',
  );
}
</script>
<template>
  <input
    type="text"
    inputmode="numeric"
    placeholder="MM/AAAA"
    maxlength="7"
    pattern="(0[1-9]|1[0-2])/[0-9]{4}"
    :value="display"
    @input="input"
  />
</template>
