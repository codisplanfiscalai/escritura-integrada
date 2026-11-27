<script setup>
import {onMounted,ref} from 'vue';
import BaseModal from './BaseModal.vue';
import {api,state} from '../lib/workspace.js';
const emit = defineEmits(['close']);
const status=ref(null), password=ref(''), code=ref(''), enrollment=ref(null), recovery=ref([]), busy=ref(false), error=ref('');
async function perform(action){
  if(busy.value)return;
  busy.value=true;error.value='';
  try{await action();}catch(e){error.value=e.message;if(e.code==='mfa_enrollment_expired')enrollment.value=null;}
  finally{busy.value=false;password.value='';code.value='';}
}
onMounted(()=>perform(async()=>{status.value=await api('/account/mfa');}));
const send=(route,body)=>api(`/account/mfa/${route}`,{method:'POST',body});
function enroll(){return perform(async()=>{enrollment.value=await send('enroll',{password:password.value});});}
function confirm(){return perform(async()=>{
  const result=await send('confirm',{code:code.value});
  state.session.csrf_token=result.csrf_token;recovery.value=result.recovery_codes;status.value={enabled:true,recovery_remaining:recovery.value.length};enrollment.value=null;
});}
function disable(){return perform(async()=>{
  const result=await send('disable',{password:password.value,code:code.value});state.session.csrf_token=result.csrf_token;status.value={enabled:false};
});}
function close(){if(!busy.value)emit('close');}
</script>
<template>
  <BaseModal title="Verificação em duas etapas" subtitle="Proteção individual da sua conta" narrow @close="close">
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <section v-if="recovery.length">
      <p>Guarde estes códigos em um local seguro, fora do Escriture. Eles são exibidos apenas agora e cada um pode ser usado uma única vez.</p>
      <ul><li v-for="item in recovery" :key="item"><code>{{item}}</code></li></ul>
      <button type="button" class="button primary" @click="close">Concluir</button>
    </section>
    <form v-else-if="enrollment" @submit.prevent="confirm">
      <p>Escaneie o QR Code no autenticador ou adicione a chave manual com TOTP de seis dígitos.</p>
      <img v-if="enrollment.qr" class="account-qr" :src="enrollment.qr" alt="QR Code para cadastrar a conta no autenticador">
      <p><strong>Conta:</strong> {{enrollment.issuer}} ({{enrollment.account}})</p>
      <label>Chave manual <input :value="enrollment.secret" readonly autocomplete="off" @focus="$event.target.select()"></label>
      <label>Código do autenticador <input v-model="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" maxlength="6" required></label>
      <button class="button primary" :disabled="busy">Ativar verificação</button>
    </form>
    <form v-else-if="status?.enabled" @submit.prevent="disable">
      <p>A verificação está ativa. Códigos de recuperação restantes: {{status.recovery_remaining}}.</p>
      <label>Senha atual <input v-model="password" type="password" autocomplete="current-password" maxlength="256" required></label>
      <label>Código do autenticador ou de recuperação <input v-model="code" autocomplete="one-time-code" maxlength="64" required></label>
      <button class="button outline" :disabled="busy">Desativar verificação</button>
    </form>
    <form v-else-if="status" @submit.prevent="enroll">
      <p>Ao ativar, novos acessos precisarão de senha e código do autenticador. As outras sessões desta conta serão encerradas.</p>
      <label>Senha atual <input v-model="password" type="password" autocomplete="current-password" maxlength="256" required></label>
      <button class="button primary" :disabled="busy">Gerar chave</button>
    </form>
    <p v-else-if="busy" role="status">Consultando a proteção da conta…</p>
  </BaseModal>
</template>

<style scoped>
.account-qr{display:block;max-width:190px;width:100%;height:auto;background:#fff;border:1px solid #dce5eb;border-radius:6px;margin:10px auto}
</style>
