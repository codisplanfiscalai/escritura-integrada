<script setup lang="ts">
import { reactive, ref, onMounted } from 'vue'
import logo from '../../src-tauri/icons/128x128.png'
import { invoke, initialized, session } from '../services/agent'
const inputLogin = ref<HTMLInputElement | null>(null)
onMounted(() => inputLogin.value?.focus())
const form = reactive({ login: '', senha: '' }),
  repeat = ref(''),
  busy = ref(false),
  error = ref('')
function clear() {
  form.login = ''
  form.senha = ''
  repeat.value = ''
  error.value = ''
}
async function submit() {
  if (busy.value) return
  error.value = ''
  busy.value = true
  try {
    if (!initialized.value && form.senha !== repeat.value)
      throw Error('A confirmação da senha não confere.')
    await invoke('sign_in', {
      login: form.login,
      password: form.senha,
      first: !initialized.value,
    })
    clear()
    await session()
  } catch (e) {
    error.value = String(e)
    form.senha = ''
    repeat.value = ''
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <div class="login-page">
    <div class="login-box">
      <div class="login-brand">
        <img class="login-logo" :src="logo" alt="Escritura Sync" />
      </div>
      <div class="badge">Escritura Sync</div>
      <h1>
        {{ initialized ? 'Acesso ao sistema' : 'Criar administrador local' }}
      </h1>
      <p class="muted">
        {{
          initialized
            ? 'Informe seu usuário e senha para abrir o sincronizador.'
            : 'Esta conta protege a instalação. A próxima etapa conecta o agente à API do Escritura.'
        }}
      </p>
      <form class="grid" @submit.prevent="submit">
        <div class="field">
          <label for="sync-login">Usuário</label>
          <input
            ref="inputLogin"
            id="sync-login"
            autofocus
            required
            v-model.trim="form.login"
            type="text"
            autocomplete="username"
            autocapitalize="none"
            spellcheck="false"
          />
        </div>
        <div class="field">
          <label for="sync-pass">Senha</label>
          <input
            id="sync-pass"
            required
            v-model="form.senha"
            type="password"
            :autocomplete="initialized ? 'current-password' : 'new-password'"
          />
        </div>
        <div v-if="!initialized" class="field">
          <label for="repeat">Confirmar senha</label
          ><input
            id="repeat"
            v-model="repeat"
            required
            type="password"
            autocomplete="new-password"
          />
        </div>
        <div v-if="error" class="alert error">{{ error }}</div>
        <button class="primary" type="submit" :disabled="busy">
          {{
            busy
              ? 'Aguarde…'
              : initialized
                ? 'Entrar'
                : 'Criar conta e continuar'
          }}
        </button>
        <button class="secondary" type="button" @click="clear">
          Limpar credenciais
        </button>
      </form>
    </div>
  </div>
</template>
