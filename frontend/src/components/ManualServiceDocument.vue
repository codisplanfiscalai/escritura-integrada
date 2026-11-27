<script setup>
import { ref, computed, nextTick } from 'vue';
import BaseModal from './BaseModal.vue';
import DateInput from './DateInput.vue';
import SectionTabs from './SectionTabs.vue';
import Icon from './Icon.vue';
import { api, ask, company, notify, scope, state } from '../lib/workspace';
import { amount, periodDate, taxId } from '../lib/format';
import { focusError } from '../lib/entry-focus';

const props = defineProps({ direction:String, period:String, targets:Array, document:Object });
const emit = defineEmits(['close','saved']);
const cid = state.companyId;
const day = periodDate(props.period);
const original = props.document;
const service = original?.service || {};
const role = original?.direction || props.direction;
const counterpart = role==='incoming' ? original?.issuer : original?.recipient;
const form = ref({direction:role,target:original?.target || company.value?.tax_id || '',number:original?.number || '',
  series:original?.series || '',key:original?.access_key || service.verification_code || '',
  issue_date:original?.issue_date || day,posting_date:original?.posting_date || day,
  declared_competence:original?.declared_competence || day,partner_name:counterpart?.name || '',
  partner_tax_id:counterpart?.tax_id || '',municipality:service.municipality || company.value?.ibge || '',
  service_code:service.service_code || '',description:service.description || '',total:service.declared?.gross ?? '',
  iss_mode:service.iss_mode || '', amounts:{...service.declared}});
delete form.value.amounts.gross;
const baseline = JSON.stringify(form.value);
const tab = ref('document'), busy = ref(false), error = ref('');
const title = computed(() => original ? 'Editar NFS-e manual' : 'Nova NFS-e manual');
const section = [{id:'document',label:'Documento'},{id:'taxes',label:'ISS e retenções'}];
const fields = [['base','Base do ISS'],['iss','ISS'],['iss_withheld','ISS retido'],['net','Valor líquido'],
  ['discount_unconditional','Desconto incondicionado'],['deductions','Deduções'],['inss','INSS retido'],
  ['irrf','IRRF retido'],['csll','CSLL retida'],['pis','PIS retido'],['cofins','Cofins retida']];

async function close() {
  if (busy.value) return;
  if (JSON.stringify(form.value)!==baseline && !await ask({title:'Descartar edição?',
    message:'As alterações na nota de serviços ainda não foram salvas.',confirmLabel:'Descartar',danger:true})) return;
  emit('close');
}
function invalid(event) {
  if (event.target.closest('#manual-service-panel-document')) tab.value='document';
}
async function save() {
  if (busy.value || state.companyId!==cid) return;
  busy.value=true; error.value='';
  try {
    const body={...form.value,total:amount(form.value.total),amounts:Object.fromEntries(
      Object.entries(form.value.amounts).filter(([,v])=>v!==''&&v!=null).map(([k,v])=>[k,amount(v)]))};
    if(original)body.version=original.version;
    const saved=await api(scope('/service-books/manual'+(original ? '/'+original.document_id : ''),cid),{
      method:original?'PUT':'POST',body});
    if(state.companyId!==cid)return;
    notify(saved.duplicate?'A nota já existe neste livro.':'Nota de serviços salva para conferência.');
    emit('saved',saved);
  } catch(e) {
    error.value=e.message;
    if (/ISS|reten|decimais/.test(e.message)) tab.value='taxes';
    else tab.value='document';
    await nextTick(); focusError('service-document-form',e.message);
  } finally { busy.value=false; }
}
</script>

<template>
  <BaseModal :title="title" :subtitle="`${company?.code} · ${company?.name} · ${role==='incoming'?'Serviços tomados':'Serviços prestados'}`" wide @close="close">
    <form id="service-document-form" class="form-body service-editor" @submit.prevent="save" @invalid.capture="invalid">
      <SectionTabs id="manual-service" label="Cadastro fiscal da NFS-e" v-model="tab" :tabs="section"/>
      <fieldset :disabled="busy">
        <div id="manual-service-panel-document" role="tabpanel" aria-labelledby="manual-service-tab-document" v-show="tab==='document'">
          <div class="section-label">Identificação da nota</div>
          <div class="form-grid three">
            <label>Operação<select v-model="form.direction">
              <option value="outgoing">Serviços prestados</option><option value="incoming">Serviços tomados</option>
            </select></label>
            <label>Número da nota<input v-model.trim="form.number" maxlength="50" required autofocus></label>
            <label>Série<input v-model.trim="form.series" maxlength="30"></label>
            <label>Emissão<DateInput v-model="form.issue_date" required/></label>
            <label>Competência do serviço<DateInput v-model="form.declared_competence" required/></label>
            <label>Data de escrituração<DateInput v-model="form.posting_date" required/></label>
            <label>Estabelecimento<select v-model="form.target" required>
              <option v-for="target in targets" :key="target" :value="target">{{ taxId(target) }}{{ target===company?.tax_id?' · Matriz':'' }}</option>
            </select></label>
            <label class="span-2">Chave de acesso ou código de verificação<input v-model.trim="form.key" maxlength="150"></label>
            <label class="span-2">{{ form.direction==='incoming'?'Prestador':'Tomador' }}<input v-model.trim="form.partner_name" maxlength="180" required></label>
            <label>CPF/CNPJ<input v-model.trim="form.partner_tax_id" maxlength="18" required></label>
            <label>Município de incidência (IBGE)<input v-model.trim="form.municipality" inputmode="numeric" pattern="[0-9]{7}" maxlength="7" required></label>
            <label>Código do serviço<input v-model.trim="form.service_code" maxlength="80" required></label>
            <label>Valor do serviço<input v-model.trim="form.total" inputmode="decimal" required></label>
            <label class="span-3">Descrição do serviço<textarea v-model.trim="form.description" maxlength="2000" rows="2" required></textarea></label>
          </div>
        </div>
        <div id="manual-service-panel-taxes" role="tabpanel" aria-labelledby="manual-service-tab-taxes" v-show="tab==='taxes'">
          <div class="section-label">Valores fiscais da nota</div>
          <div class="form-grid three">
            <label>ISS retido por<select v-model="form.iss_mode"><option value="">Não informado</option>
              <option value="1">Sem retenção</option><option value="2">Tomador</option><option value="3">Intermediário</option>
            </select></label>
            <label v-for="([key,label]) in fields" :key="key">{{ label }}<input v-model.trim="form.amounts[key]" inputmode="decimal" placeholder="Não informado"></label>
          </div>
        </div>
      </fieldset>
      <p v-if="error" class="message error" role="alert">{{ error }}</p>
    </form>
    <template #footer>
      <span class="footer-hint"><Icon name="filecheck" :size="15"/>Lançamento manual · conferência antes da escrituração</span>
      <div class="actions"><button class="button" :disabled="busy" @click="close">Cancelar</button>
        <button type="submit" form="service-document-form" class="button primary" :disabled="busy"><Icon name="check"/>Salvar nota</button></div>
    </template>
  </BaseModal>
</template>

<style scoped>
.service-editor fieldset{border:0;padding:0;margin:12px 0 0;min-width:0}
.service-editor .span-3{grid-column:1/-1}
</style>
