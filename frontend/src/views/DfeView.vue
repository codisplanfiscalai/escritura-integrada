<script setup>
import {watch,onMounted,onActivated,onDeactivated,onUnmounted} from 'vue';
import FiscalReceptionWorkspace from '../components/FiscalReceptionWorkspace.vue';
import {state,api,can,scope} from '../lib/workspace';
import {createReception} from '../lib/reception.js';
const controller=createReception({state,api,can,scope,provider:'nfe_distribution'});
watch(()=>[state.companyId,state.period,state.module,state.session?.user?.id,JSON.stringify(state.session?.permissions||{})],controller.reset,{flush:'sync'});
watch(()=>state.refresh,()=>controller.load());
onMounted(controller.activate);onActivated(controller.activate);onDeactivated(controller.deactivate);onUnmounted(controller.deactivate);
</script>
<template><FiscalReceptionWorkspace :controller="controller"/></template>
