<script setup lang="ts">
import { ref } from 'vue'
import { chooseFolder, pathLabel } from '../services/agent'

const paths = defineModel<string[]>({ required: true })
const input = ref('')
const error = ref('')
const picking = ref(false)
function add(value: string) {
  const path = value.trim()
  if (path && !paths.value.includes(path)) paths.value = [...paths.value, path]
  input.value = ''
}
async function browse() {
  picking.value = true
  try {
    const path = await chooseFolder()
    if (path) add(path)
    error.value = ''
  } catch (e) {
    error.value = String(e)
  } finally {
    picking.value = false
  }
}
</script>
<template>
  <div class="folder-picker">
    <button type="button" class="secondary" :disabled="picking" @click="browse">
      Escolher pasta neste computador
    </button>
    <div class="sync-controls">
      <label
        >Caminho local ou de rede<input
          v-model="input"
          placeholder="Informe o caminho completo"
          @keydown.enter.prevent="add(input)" /></label
      ><button
        type="button"
        class="secondary"
        :disabled="!input.trim()"
        @click="add(input)"
      >
        Adicionar caminho
      </button>
    </div>
    <ul v-if="paths.length" class="folder-list">
      <li v-for="p in paths" :key="p">
        <span>{{ pathLabel(p) }}</span
        ><button
          type="button"
          class="secondary"
          :aria-label="'Remover ' + pathLabel(p)"
          @click="paths = paths.filter((item) => item !== p)"
        >
          Remover
        </button>
      </li>
    </ul>
    <p v-if="error" role="alert">{{ error }}</p>
  </div>
</template>
