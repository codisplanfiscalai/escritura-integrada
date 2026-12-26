<script setup>
import { computed, ref, watch } from 'vue';
import Icon from './Icon.vue';
import { rtcTestOnly } from '../lib/assessment-preparation.js';
import { dateTime, value } from '../lib/assisted-presentation';

const props = defineProps({ period: String, rows: Array, loading: Boolean, error: String });
defineEmits(['open-assessments']);
const expanded = ref(null);
watch(() => props.period, () => { expanded.value = null; });
const taxes = ['CBS', 'IBS', 'ISS'];
const summaries = computed(() => taxes.map(tax => {
  const rows = props.rows.filter(row => row.tax.toUpperCase() === tax);
  return { tax, count: rows.length, review: rows.filter(row => row.stale).length };
}));
const fields = [['debit_cents','Débitos'], ['credit_cents','Créditos'], ['payable_cents','A recolher'], ['carry_credit_cents','A transportar']];
const isTrial=row=>rtcTestOnly(props.period,row.tax);
const fieldsFor=row=>isTrial(row)?[['debit_cents','Débitos (teste)'],['credit_cents','Créditos (teste)'],['payable_cents','Exigível'],['carry_credit_cents','Transportável']]:fields;
const amountFor=(row,key)=>isTrial(row)&&['payable_cents','carry_credit_cents'].includes(key)?0:row.snapshot[key];
</script>

<template>
  <section class="panel rtc-register-summary">
    <div class="rtc-panel-heading">
      <div><h2>Resumo da escrituração</h2><p class="rtc-note">Competência {{ period.split('-').reverse().join('/') }}</p></div>
      <button class="text-button" type="button" @click="$emit('open-assessments')">Apurações e ajustes <Icon name="arrow" :size="14"/></button>
    </div>
    <dl class="rtc-register-totals">
      <div v-for="item in summaries" :key="item.tax">
        <dt>{{ item.tax }}</dt><dd>{{ item.count }} {{ item.count === 1 ? 'memória' : 'memórias' }}</dd>
        <small v-if="item.review" class="rtc-warning-text">{{ item.review }} para revisar</small>
      </div>
    </dl>
  </section>
  <section class="panel rtc-flow-list">
    <header class="rtc-block-heading"><h2>Memórias escrituradas</h2></header>
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <p v-else-if="loading && !rows.length" class="rtc-empty" role="status">Consultando memórias…</p>
    <p v-else-if="!rows.length" class="rtc-empty">Nenhuma memória de CBS, IBS ou ISS nesta competência.</p>
    <article v-for="row in rows" :key="row.id" class="rtc-flow-row">
      <div class="rtc-panel-heading">
        <div><h3>{{ row.tax.toUpperCase() }} · {{isTrial(row)?'Memória de teste':'Memória'}} #{{ row.id }}</h3><p v-if="row.created_at" class="rtc-note">{{ dateTime(row.created_at) }}</p></div>
        <div class="rtc-inline-actions">
          <span class="badge rtc-status" :data-tone="row.stale ? 'difference' : 'matching'">{{ row.stale ? 'Origem alterada · revisar' : 'Origem preservada' }}</span>
          <button type="button" class="button small" :aria-expanded="expanded === row.id" @click="expanded = expanded === row.id ? null : row.id">
            {{ expanded === row.id ? 'Fechar memória' : 'Ver memória' }}
          </button>
        </div>
      </div>
      <dl class="rtc-flow-values">
        <div v-for="[key, label] in fieldsFor(row)" :key="key"><dt>{{ label }}</dt><dd>{{ value(amountFor(row,key)) }}</dd></div>
      </dl>
      <p v-if="isTrial(row)" class="rtc-note">Somente teste, sem saldo exigível ou transportável.<span v-if="!row.snapshot.rtc_transition?.simulation_only"> Memória histórica anterior ao calendário; revisar.</span></p>
      <section v-if="expanded === row.id" class="rtc-row-detail" :aria-label="'Memória #' + row.id">
        <p v-if="row.source">{{ row.source }}</p>
        <p v-if="row.responsible" class="rtc-note">Conferência por {{ row.responsible }}</p>
        <p v-if="row.snapshot.scope_note" class="rtc-note">{{ row.snapshot.scope_note }}</p>
        <div v-if="row.snapshot.entries?.length" class="table-scroll" tabindex="0" role="region" aria-label="Bases da memória">
          <table>
            <thead><tr><th>Documento</th><th>Regra</th><th>Base</th><th>Alíquota</th><th>Resultado</th><th>Natureza</th><th>Fundamento</th></tr></thead>
            <tbody><tr v-for="(entry, index) in row.snapshot.entries" :key="index">
              <td>{{ entry.document_number }} · v{{ entry.document_version }}</td><td>#{{ entry.rule_id }} · v{{ entry.rule_version }}</td>
              <td>{{ value(entry.base_cents) }}</td><td>{{ entry.rate }}%</td><td>{{ value(entry.result_cents) }}</td>
              <td>{{ entry.effect === 'debit' ? 'Débito' : 'Crédito' }}</td><td>{{ entry.reason }} · {{ entry.source }}</td>
            </tr></tbody>
          </table>
        </div>
        <button type="button" class="text-button" @click="$emit('open-assessments')">Abrir apurações e ajustes <Icon name="arrow" :size="14"/></button>
      </section>
    </article>
  </section>
</template>
