<script setup>
import { dateTime } from '../lib/assisted-presentation';

defineProps({ data: Object, editable: Boolean, configurable: Boolean });
defineEmits(['request-action', 'enable-ibs', 'configure']);
const service = { debito:'Débitos CBS', credito:'Créditos CBS', pagamento:'Pagamentos CBS', recolhimento:'Recolhimentos CBS' };
const stamp = value => value ? dateTime(value) : 'Sem retorno';
const label = state => ({ incerta:'Abertura incerta', fila:'Na fila', concluida:'Concluída', erro:'Erro', aguardando:'Aguardando', abrindo:'Abrindo' })[state] || state;
</script>

<template>
  <div class="rtc-sync">
    <section class="panel rtc-flow-list">
      <header class="rtc-block-heading rtc-panel-heading">
        <div><h2>Cobertura por serviço</h2><p class="rtc-note">Retornos da empresa no ambiente selecionado.</p></div>
        <details v-if="configurable" class="rtc-inline-menu">
          <summary>Configurar integrações</summary>
          <div class="rtc-inline-actions">
            <button class="text-button" type="button" @click="$emit('configure')">Configurar integração CBS</button>
            <button class="text-button" type="button" @click="$emit('enable-ibs')">Habilitar integração IBS</button>
          </div>
        </details>
      </header>
      <ul class="rtc-coverage">
        <li v-for="item in data.services" :key="item.kind">
          <strong>{{ service[item.kind] || item.kind }}</strong>
          <span class="rtc-note">Último retorno</span>
          <span>{{ stamp(item.last) }}</span>
          <span class="badge rtc-status" :data-tone="item.last ? (item.coverage === 'Retornos incrementais' ? 'matching' : 'difference') : 'neutral'">{{ item.coverage }}</span>
        </li>
      </ul>
      <p v-if="!data.services?.length" class="rtc-empty">Nenhum retorno registrado neste ambiente.</p>
      <div v-if="data.ibs_pending?.length" class="rtc-flow-row">
        <h3>Arquivos IBS pendentes</h3>
        <p v-for="item in data.ibs_pending" :key="item.request_id" class="rtc-note">{{ item.request_id }} · {{ item.received }} de {{ item.total }} partes recebidas · {{ item.detail }}</p>
      </div>
    </section>

    <section class="panel rtc-flow-list">
      <header class="rtc-block-heading"><h2>Histórico de consultas</h2><p class="rtc-note">A competência selecionada filtra a conferência local.</p></header>
      <p v-if="!data.jobs.length" class="rtc-empty">Nenhuma consulta solicitada neste ambiente.</p>
      <article v-for="item in data.jobs" :key="item.id" class="rtc-flow-row">
        <div class="rtc-panel-heading">
          <h3>{{ service[item.kind] || item.kind }}</h3>
          <span class="badge rtc-status" :data-tone="item.state === 'erro' ? 'exception' : item.state === 'incerta' ? 'difference' : 'neutral'">{{ label(item.state) }}</span>
        </div>
        <dl class="rtc-flow-values">
          <div><dt>Solicitada em</dt><dd>{{ dateTime(item.created) }}</dd></div>
          <div><dt>Último retorno</dt><dd>{{ stamp(item.last_return) }}</dd></div>
          <div><dt>Tíquete</dt><dd>{{ item.ticket || '—' }}</dd></div>
        </dl>
        <p v-if="item.detail" class="rtc-job-detail"><strong>{{ item.state === 'erro' ? 'Motivo do erro' : 'Detalhe' }}</strong> {{ item.detail }}</p>
        <div v-if="editable && item.state === 'incerta'" class="rtc-inline-actions">
          <button type="button" class="text-button" @click="$emit('request-action', 'recover', item.id)">Informar tíquete</button>
          <button type="button" class="text-button" @click="$emit('request-action', 'release', item.id)">Encerrar tentativa</button>
        </div>
      </article>
    </section>
  </div>
</template>
