<script setup>
import { ref } from 'vue';
import Icon from '../components/Icon.vue';
import { state } from '../lib/workspace';
import PostgresManagerView from './PostgresManagerView.vue';

const catalog = ref(false);
</script>

<template>
  <PostgresManagerView v-if="state.session?.user?.role !== 'admin' || catalog" />
  <div v-else class="view">
    <header class="view-heading">
      <div><h1>Administração PostgreSQL</h1><p>Servidor de dados do Escritura</p></div>
    </header>
    <section class="panel pgadmin-launcher">
      <Icon name="layers" class="pgadmin-icon" />
      <div>
        <h2>pgAdmin 4</h2>
        <p>Abra o console oficial para explorar servidores, executar consultas SQL, administrar permissões e fazer backups.</p>
        <p v-if="!state.session?.pgadmin_url" class="message warning">
          Configure o endereço do console em <code>ESCRITURA_PGADMIN_URL</code> no servidor e entre novamente.
        </p>
        <div class="pgadmin-actions">
          <a v-if="state.session?.pgadmin_url" :href="state.session.pgadmin_url" target="_blank"
            rel="noopener noreferrer" class="button primary">Abrir pgAdmin 4 <Icon name="arrow"/></a>
          <button class="button" type="button" @click="catalog = true">Consultar catálogo no Escritura</button>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.pgadmin-launcher{display:grid;grid-template-columns:3.5rem minmax(0,1fr);gap:1.2rem;padding:1.5rem;max-width:48rem}
.pgadmin-launcher h2{margin:0 0 .35rem}
.pgadmin-icon{width:3rem;height:3rem;color:var(--primary,#154454);padding:.6rem;background:#edf3f5;border-radius:.65rem}
.pgadmin-actions{display:flex;gap:.65rem;flex-wrap:wrap;margin-top:1.1rem}
</style>
