<script setup>
import { onMounted, ref, watch } from 'vue';

const props = defineProps({ modelValue: String, required: Boolean });
const emit = defineEmits(['update:modelValue']);
const field = ref(null),
  display = ref('');
const valid = /^(0[1-9]|1[0-2])\/(?!0000)\d{4}$/;
let lastEmitted;
function validate() {
  const missing = props.required && !display.value;
  const invalid = display.value && !valid.test(display.value);
  field.value?.setCustomValidity(
    missing ? 'Informe a competência.' : invalid ? 'Informe um mês e um ano válidos no formato MM/AAAA.' : '',
  );
}
watch(
  () => props.modelValue,
  (value) => {
    if (value !== lastEmitted) display.value = value ? value.split('-').reverse().join('/') : '';
    validate();
  },
  { immediate: true },
);
onMounted(validate);
function input(event) {
  const digits = event.target.value.replace(/\D/g, '').slice(0, 6);
  display.value = digits.length > 2 ? digits.slice(0, 2) + '/' + digits.slice(2) : digits;
  event.target.value = display.value;
  lastEmitted = valid.test(display.value) ? display.value.split('/').reverse().join('-') : '';
  validate();
  emit('update:modelValue', lastEmitted);
}
</script>
<template>
  <input
    ref="field"
    type="text"
    inputmode="numeric"
    placeholder="MM/AAAA"
    maxlength="7"
    :required="required"
    :value="display"
    @input="input"
  />
</template>
