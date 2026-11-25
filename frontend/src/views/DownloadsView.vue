<script setup>
import { onMounted, ref } from 'vue';
import Icon from '../components/Icon.vue';
import { api } from '../lib/workspace';
const groups = [
  { key: 'sync', name: 'Escritura Sync' },
  { key: 'escritura', name: 'Escritura Integrada' },
];
const platforms = { 'windows-x64': 'Windows 64 bits', 'macos-arm64': 'macOS Apple Silicon',
  'macos-x64': 'macOS Intel', 'linux-amd64': 'Linux amd64' };
const files = ref([]), loading = ref(true), error = ref('');
const sizes = new Intl.NumberFormat('pt-BR', {maximumFractionDigits: 1});
onMounted(async () => {
  try { files.value = (await api('/downloads')).files; }
  catch (failure) { error.value = failure.message; }
  finally { loading.value = false; }
});
</script>

<template>
  <div class="view">
    <header class="view-heading"><div><h1>Downloads</h1><p>Instaladores disponíveis nesta versão da aplicação.</p></div></header>
    <p v-if="loading" role="status">Carregando instaladores…</p>
    <p v-else-if="error" role="alert" class="message error">{{ error }}</p>
    <p v-else-if="!files.length" class="message info">Esta instalação ainda não contém pacotes de download.</p>
    <section v-for="group in groups" v-show="files.some(file => file.product === group.key)" :key="group.key" class="panel panel-body downloads">
      <h2>{{ group.name }}</h2>
      <div class="table-scroll"><table>
        <thead><tr><th>Plataforma</th><th>Versão</th><th>Tamanho</th><th>Instalador</th></tr></thead>
        <tbody><tr v-for="file in files.filter(item => item.product === group.key)" :key="file.name">
          <td>{{ platforms[file.platform] }}</td><td>{{ file.version }}</td>
          <td>{{ sizes.format(file.size / 1024 ** 2) }} MiB</td>
          <td><a class="button" :href="'/api/downloads/' + encodeURIComponent(file.name)" :title="'SHA-256 ' + file.sha256" download>
            <Icon name="download" /> {{ file.name.endsWith('.zip') ? 'Baixar ZIP portátil' : 'Baixar instalador' }}
          </a></td>
        </tr></tbody>
      </table></div>
    </section>
  </div>
</template>

<style scoped>
.downloads { margin-bottom:1rem; }
.downloads h2 { margin:.75rem 0; }
.downloads a { text-decoration:none; }
</style>
