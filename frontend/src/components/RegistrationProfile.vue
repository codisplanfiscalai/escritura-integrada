<script setup>
import {computed} from 'vue';
import StateRegistrationFields from './StateRegistrationFields.vue';
const props=defineProps({model:{type:Object,required:true}});
const cnaes=computed({get:()=>props.model.secondary_cnaes?.join(', ')||'',set:v=>props.model.secondary_cnaes=v.split(/[,;\n]/).map(x=>x.trim()).filter(Boolean)});
</script>
<template><div class="form-grid"><label>Natureza jurídica<input v-model="model.legal_nature"/></label><label>Situação cadastral<input v-model="model.registration_status"/></label><label>Complemento<input v-model="model.complement"/></label><label class="span-2">CNAEs secundários, separados por vírgula<input v-model="cnaes"/></label></div><StateRegistrationFields :model="model"/><small v-if="model.lookup_date">Última consulta aplicada: {{model.lookup_source}} · {{model.lookup_date}}</small></template>
