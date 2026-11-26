<script setup>
import { tone } from '../lib/assisted-presentation';
defineProps({ status: String });
</script>
<template>
  <span v-if="status" class="badge rtc-status" :data-tone="tone(status)"><span class="dot" />{{ status }}</span>
</template>
