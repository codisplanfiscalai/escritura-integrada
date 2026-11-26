<script setup>
import {ref} from 'vue';
import BaseModal from './BaseModal.vue';
import {api, notify, saveDownload} from '../lib/workspace';
const props = defineProps({certificate:{type:Object,required:true}});
const emit = defineEmits(['close']);
const password = ref(''), busy = ref(false), error = ref('');
async function download() {
  if (busy.value || !password.value) return;
  busy.value = true; error.value = '';
  const company = props.certificate;
  try {
    const result = await api('/certificates/'+company.id+'/download',{
      method:'POST',responseType:'blob',body:{password:password.value,version:company.version},
    });
    saveDownload(result,'a1-empresa-'+company.id+'.pfx');
    notify('Certificado A1 preparado para download.');
    emit('close');
  } catch (e) { error.value = e.message; }
  finally { password.value = ''; busy.value = false; }
}
</script>

<template>
  <BaseModal title="Baixar certificado A1" :subtitle="certificate.name" @close="!busy&&emit('close')">
    <form id="certificate-download" @submit.prevent="download">
      <label>Senha original de proteção do A1
        <input v-model="password" type="password" autocomplete="off" maxlength="4096" required :disabled="busy">
      </label>
      <p>O arquivo PFX mantém a senha do certificado. Guarde-o em local protegido.</p>
      <p v-if="error" class="message error" role="alert">{{ error }}</p>
    </form>
    <template #footer>
      <button class="button" :disabled="busy" @click="emit('close')">Cancelar</button>
      <button class="button primary" form="certificate-download" type="submit" :disabled="busy">Baixar PFX</button>
    </template>
  </BaseModal>
</template>
