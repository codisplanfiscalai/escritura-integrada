<script setup>
import {computed} from 'vue';
import {identity} from '../lib/installation-identity.js';
defineProps({dark:{type:Boolean,default:false}});
const builtin=computed(()=>!identity.logo&&!identity.logo_dark&&identity.display_name==='Escriture');
</script>

<template>
  <img v-if="builtin" class="brand-wordmark" :src="dark?'/escriture-wordmark-dark.svg':'/escriture-wordmark.svg'" alt="Escriture">
  <div v-else class="installation-brand">
    <img :src="(dark&&identity.logo_dark)||identity.logo||identity.logo_dark||identity.icon||'/brand.svg'" alt="">
    <strong>{{identity.display_name}}</strong>
  </div>
</template>
