<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { user, invoke, date } from '../services/agent'
import BasePage from '../components/base/BasePage.vue'
import BaseSectionCard from '../components/base/BaseSectionCard.vue'
const list = ref<
    {
      login: string
      admin: boolean
      active: boolean
      last_login: number | null
    }[]
  >([]),
  login = ref(''),
  pass = ref(''),
  old = ref(''),
  fresh = ref(''),
  admin = ref(false),
  message = ref(''),
  busy = ref(false)
async function call(action: string, who = '', enabled = true) {
  busy.value = true
  message.value = ''
  try {
    const result = await invoke<typeof list.value>('accounts', {
      action,
      login: who || login.value,
      password: action === 'password' ? fresh.value : pass.value,
      old: old.value,
      enabled,
      admin: admin.value,
    })
    if (action === 'password') {
      old.value = ''
      fresh.value = ''
      message.value = 'Senha atualizada.'
    } else {
      list.value = result
      login.value = ''
      pass.value = ''
    }
  } catch (e) {
    message.value = String(e)
  } finally {
    busy.value = false
  }
}
onMounted(() => {
  if (user.value?.admin) call('list')
})
</script>
<template>
  <BasePage title="Usuários e segurança" eyebrow="Configuração" icon="shield"
    ><p v-if="message" class="sync-feedback" role="status">{{ message }}</p>
    <BaseSectionCard title="Minha senha"
      ><form class="sync-form" @submit.prevent="call('password')">
        <label
          >Senha atual<input
            v-model="old"
            type="password"
            autocomplete="current-password"
            required /></label
        ><label
          >Nova senha<input
            v-model="fresh"
            type="password"
            autocomplete="new-password"
            required
            minlength="10"
        /></label>
        <div>
          <button class="primary" :disabled="busy">Alterar minha senha</button>
        </div>
      </form></BaseSectionCard
    >
    <BaseSectionCard v-if="user?.admin" title="Acesso ao painel local"
      ><form class="sync-form" @submit.prevent="call('create')">
        <label
          >Usuário<input
            v-model.trim="login"
            required
            minlength="2"
            maxlength="64" /></label
        ><label
          >Senha inicial<input
            v-model="pass"
            type="password"
            required
            minlength="10"
            autocomplete="new-password" /></label
        ><label class="sync-check"
          ><input type="checkbox" v-model="admin" />Administrador da
          instalação</label
        >
        <div>
          <button class="primary" :disabled="busy">Adicionar usuário</button>
        </div>
      </form>
      <table class="sync-table">
        <thead>
          <tr>
            <th>Usuário</th>
            <th>Perfil</th>
            <th>Último acesso</th>
            <th>Acesso</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="u in list" :key="u.login">
            <td>{{ u.login }}</td>
            <td>{{ u.admin ? 'Administrador' : 'Consulta' }}</td>
            <td>{{ date(u.last_login) }}</td>
            <td>
              <button
                :disabled="busy || u.login === user.login"
                class="secondary"
                @click="call('enable', u.login, !u.active)"
              >
                {{ u.active ? 'Desativar' : 'Ativar' }}
              </button>
            </td>
          </tr>
        </tbody>
      </table></BaseSectionCard
    ></BasePage
  >
</template>
