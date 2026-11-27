<script setup lang="ts">
import { useRoute } from 'vue-router'
import BasePage from '../../../components/base/BasePage.vue'
import CompanySettings from '../components/CompanySettings.vue'
import { useSessionStore } from '../../../stores/session'
import { desktopAgent } from '../navigation'
const session=useSessionStore()
const route=useRoute()
</script>

<template>
  <CompanySettings v-if="desktopAgent() && session.activeCompanyId"
    :company-id="session.activeCompanyId" :section="String(route.query.configurar || 'conexao')" />
  <BasePage v-else title="Configurações" icon="settings">
    <p>Selecione o estabelecimento no cadastro de empresas da instalação desktop.</p>
    <RouterLink to="/empresas">Abrir cadastro de empresas</RouterLink>
  </BasePage>
</template>
