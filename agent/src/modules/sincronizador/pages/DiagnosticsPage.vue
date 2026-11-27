<script setup lang="ts">
import BaseSectionCard from '../../../components/base/BaseSectionCard.vue'
import {
  snapshot,
  workerLabel,
  networkLabel,
  date,
  cnpj,
} from '../agent'
</script>
<template>
  <div class="sync-module">
    <div v-if="snapshot" class="sync-dashboard-grid">
      <BaseSectionCard title="Monitor local"
        ><dl class="sync-kv">
          <dt>Versão instalada</dt>
          <dd>{{ snapshot.version }}</dd>
          <dt>Processo de sincronização</dt>
          <dd>{{ workerLabel }}</dd>
          <dt>PID do monitor</dt>
          <dd>{{ snapshot.worker_running ? snapshot.worker_pid : '—' }}</dd>
          <dt>Último sinal do processo</dt>
          <dd>{{ date(snapshot.heartbeat) }}</dd>
          <dt>Última varredura</dt>
          <dd>{{ date(snapshot.scanned) }}</dd>
          <dt>Arquivos conhecidos</dt>
          <dd>{{ snapshot.counts.total }}</dd>
        </dl>
        </BaseSectionCard
      >
      <BaseSectionCard title="Integração com o Escritura"
        ><dl class="sync-kv">
          <dt>Servidor</dt>
          <dd>{{ snapshot.config?.url || 'Conexão pendente' }}</dd>
          <dt>CNPJ autorizado</dt>
          <dd>{{ cnpj(snapshot.config?.est || '—') }}</dd>
          <dt>Comunicação</dt>
          <dd>{{ networkLabel(snapshot.net) }}</dd>
          <dt>Último contato</dt>
          <dd>{{ date(snapshot.contact) }}</dd>
          <dt>Retomar a partir de</dt>
          <dd>
            {{
              snapshot.net_until > Date.now() / 1000
                ? date(snapshot.net_until)
                : 'Disponível'
            }}
          </dd>
        </dl>
        </BaseSectionCard
      >
    </div>
  </div>
</template>
