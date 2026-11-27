<script setup>
import { ref, watch } from 'vue';
import CertificateDownload from './CertificateDownload.vue';
import { api, state } from '../lib/workspace';
import { dateTime, taxId } from '../lib/format';
import { certificateStates } from '../lib/certificates';
const props = defineProps({companyId:Number});
const certificate = ref(null), showDownload = ref(false), error = ref('');
watch(() => [props.companyId,state.session?.user?.id,state.certificateRefresh], async ([id],_,onCleanup) => {
  certificate.value = null; showDownload.value = false; error.value = '';
  if (!id) return;
  const request = new AbortController();
  onCleanup(() => request.abort());
  try {
    const row = await api('/companies/'+id+'/certificate',{signal:request.signal});
    if (!request.signal.aborted) certificate.value = row;
  } catch(e) { if (!request.signal.aborted) error.value = e.message; }
},{immediate:true});
</script>

<template>
  <div class="company-certificate">
    <strong>Certificado A1 da empresa</strong>
    <p v-if="error" class="message warning" role="alert">{{ error }}</p>
    <p v-else-if="!certificate">Consultando o cofre…</p>
    <p v-else>
      {{ certificateStates[certificate.status] }}
      <span v-if="certificate.holder_cnpj"> · Titular {{ taxId(certificate.holder_cnpj) }}</span>
      <span v-if="certificate.certificate"> · Validade {{ dateTime(certificate.certificate.valid_until) }}</span>
    </p>
    <button v-if="certificate?.configured && state.session?.user?.role==='admin' && !state.session.demo"
      class="button small" @click="showDownload=true">Baixar A1</button>
    <CertificateDownload v-if="showDownload" :certificate="certificate" @close="showDownload=false"/>
  </div>
</template>

<style scoped>
.company-certificate{margin-top:15px;padding:12px;border:1px solid var(--line);border-radius:8px}
.company-certificate .button{margin-top:8px}
</style>
