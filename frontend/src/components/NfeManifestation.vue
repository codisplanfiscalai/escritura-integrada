<script setup>
import { computed, onMounted, ref } from 'vue';
import BaseModal from './BaseModal.vue';
import { api, scope } from '../lib/workspace';

const props = defineProps({row: {type:Object,required:true}, companyId: {type:Number,required:true}});
const emit = defineEmits(['close']);
const view = ref(null), action = ref(null), justification = ref(''), confirmed = ref(false);
const busy = ref(false), error = ref(''), feedback = ref('');
const labels = {
  210210:'Ciência da emissão', 210200:'Confirmação da operação',
  210220:'Desconhecimento da operação', 210240:'Operação não realizada',
};
const states = {
  registered:'Registrado e vinculado', registered_unlinked:'Registrado, vínculo pendente',
  rejected:'Rejeitado pela SEFAZ', uncertain:'Resultado incerto', sending:'Aguardando retorno',
};
const path = scope('/reception/nfe_distribution/manifestation/'+props.row.receipt_key+'/'+props.row.nsu,props.companyId);
const needsReason = computed(() => action.value?.event==='210240' && !action.value.retry);

async function reload() {
  view.value = await api(path);
  action.value = null;
  confirmed.value = false;
  justification.value = '';
}
async function refresh() {
  busy.value = true;
  error.value = '';
  try { await reload(); }
  catch (e) { error.value = e.message; }
  finally { busy.value = false; }
}
function select(candidate) {
  action.value = candidate;
  confirmed.value = false;
  justification.value = '';
  error.value = '';
  feedback.value = '';
}
async function send() {
  if (!confirmed.value || !action.value || busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    const result = await api(path,{method:'POST',body:{
      event:action.value.event, retry:action.value.retry, revision:view.value.revision,
      confirmed:true, justification:justification.value,
    }});
    feedback.value = [states[result.state],result.status_code,result.protocol].filter(Boolean).join(' · ');
    await reload();
  } catch (e) {
    error.value = e.message;
    action.value = null;
    confirmed.value = false;
  } finally { busy.value = false; }
}
onMounted(refresh);
</script>

<template>
  <BaseModal title="Manifestação de NF-e" wide @close="emit('close')">
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <p v-if="feedback" role="status">{{ feedback }}</p>
    <p v-if="busy && !view" role="status">Consultando o histórico local…</p>
    <div v-if="view">
      <p>{{ view.environment==='production' ? 'Produção' : 'Homologação' }} · CNPJ {{ view.establishment }}</p>
      <p>Chave da NF-e <code>{{ view.access_key }}</code></p>
      <p>{{ view.complete_xml ? 'XML completo encontrado no acervo.' : 'XML completo ainda indisponível. Acompanhe as próximas consultas DF-e.' }}</p>
      <p v-if="view.blocked_reason" class="message warning">{{ view.blocked_reason }}</p>
      <div class="toolbar">
        <button v-for="candidate in view.actions" :key="candidate.event" type="button" class="button"
          :aria-pressed="action?.event===candidate.event" :disabled="busy" @click="select(candidate)">
          {{ candidate.retry ? 'Repetir tentativa · ' : '' }}{{ labels[candidate.event] }}
        </button>
        <button type="button" class="button" :disabled="busy" @click="refresh">Atualizar histórico</button>
      </div>
      <form v-if="action" @submit.prevent="send">
        <p v-if="action.retry">Reenvio do mesmo evento assinado, com a mesma sequência e o mesmo lote.</p>
        <p v-else-if="action.event==='210210'">Ciência é uma manifestação não conclusiva e pode disponibilizar o XML.</p>
        <p v-else-if="action.event==='210220'">Use este evento somente quando a operação for efetivamente desconhecida.</p>
        <p v-else-if="action.event==='210200'">Confirme a operação e, quando houver circulação, o recebimento da mercadoria.</p>
        <label v-if="needsReason">Justificativa
          <textarea v-model.trim="justification" required minlength="15" maxlength="255" :disabled="busy"></textarea>
        </label>
        <label><input v-model="confirmed" type="checkbox" :disabled="busy"> Confirmo o evento e o CNPJ destinatário acima.</label>
        <button type="submit" class="button primary" :disabled="busy || !confirmed || (needsReason && justification.length<15)">
          {{ busy ? 'Enviando…' : 'Enviar à SEFAZ' }}
        </button>
      </form>
      <div v-if="view.history.length" class="table-scroll">
        <table>
          <thead><tr><th>Evento</th><th>Sequência</th><th>Retorno</th><th>Protocolo</th></tr></thead>
          <tbody>
            <tr v-for="entry in view.history" :key="entry.lot">
              <td>{{ labels[entry.event] }}</td><td>{{ entry.sequence }}</td>
              <td>{{ states[entry.state] }} <span v-if="entry.status_code">{{ entry.status_code }}</span>
                <small v-if="entry.reason">{{ entry.reason }}</small></td>
              <td>{{ entry.protocol || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <button v-else-if="!busy" class="button" type="button" @click="refresh">Tentar novamente</button>
  </BaseModal>
</template>
