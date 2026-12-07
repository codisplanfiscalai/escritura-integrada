<script setup>
import { computed } from 'vue';
import { renderValue } from '../lib/product-analysis';
const props = defineProps({
  rows: { type: Array, default: () => [] },
  labels: { type: Object, default: () => ({}) },
  columns: Array,
  action: String,
});
defineEmits(['open']);
const keys = computed(
  () =>
    props.columns ||
    [...new Set(props.rows.flatMap((row) => Object.keys(row)))].filter(
      (k) => !k.startsWith('_') && k !== 'sku',
    ),
);
</script>
<template>
  <div class="table-scroll">
    <table>
      <thead>
        <tr>
          <th v-for="k in keys" :key="k">{{ labels[k] || k }}</th>
          <th v-if="action">Detalhe</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(r, i) in rows" :key="i">
          <td v-for="k in keys" :key="k">{{ renderValue(k, r[k]) }}</td>
          <td v-if="action">
            <button class="text-button" @click="$emit('open', r)">{{ action }}</button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="keys.length + 1">Nenhum registro neste recorte.</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
