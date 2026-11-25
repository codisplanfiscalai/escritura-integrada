<script setup lang="ts">
import { ref, watch } from 'vue'
import BasePage from '../../../components/base/BasePage.vue'
import BaseSectionCard from '../../../components/base/BaseSectionCard.vue'
import FolderPicker from '../components/FolderPicker.vue'
import { snapshot, invoke, refresh, date, pathLabel, type Config } from '../agent'

const props = defineProps<{ companyId: number; savedConfig: Config | null; recursiveSetting: boolean }>()
const paths = ref<string[]>([]),
  recursive = ref(false),
  message = ref(''),
  busy = ref(false)
watch(
  () =>
    JSON.stringify([props.savedConfig?.dirs, props.recursiveSetting]),
  () => {
    paths.value = [...(props.savedConfig?.dirs || [])]
    recursive.value = props.recursiveSetting
  },
  { immediate: true },
)
async function save() {
  busy.value = true
  message.value = ''
  try {
    await invoke('configure_folders', {
      companyId: props.companyId,
      dirs: paths.value,
      recursive: recursive.value,
    })
    await refresh()
    message.value = 'Pastas salvas. Uma varredura foi solicitada.'
  } catch (e) {
    message.value = String(e)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <BasePage class="sync-module" title="Pastas monitoradas" eyebrow="Sincronização" icon="docs">
    <div v-if="!savedConfig" class="sync-notice">
      Configure a conexão com o Escritura para ativar o monitoramento.

    </div>
    <template v-else
      ><BaseSectionCard title="Pastas autorizadas"
        ><FolderPicker v-model="paths" /><label class="sync-check"
          ><input type="checkbox" v-model="recursive" />Incluir subpastas destas
          origens</label
        >
        <div class="actions">
          <button
            class="primary"
            :disabled="busy"
            @click="save"
          >
            Salvar pastas
          </button>
        </div>
        <p v-if="message" role="status">{{ message }}</p></BaseSectionCard
      >
      <BaseSectionCard title="Última varredura por pasta"
        ><div class="sync-table-wrap">
          <table class="sync-table">
            <thead>
              <tr>
                <th>Pasta</th>
                <th>Verificada em</th>
                <th>Encontrados</th>
                <th>Novos na fila</th>
                <th>Situação</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="f in snapshot?.folders || []" :key="f.path">
                <td>{{ pathLabel(f.path) }}</td>
                <td>{{ date(f.checked) }}</td>
                <td>{{ f.checked ? f.count : '—' }}</td>
                <td>{{ f.checked ? f.added : '—' }}</td>
                <td>
                  {{
                    f.detail ||
                    (f.checked ? 'Verificada' : 'Aguardando varredura')
                  }}
                </td>
              </tr>
            </tbody>
          </table>
        </div></BaseSectionCard
      ></template
    >
  </BasePage>
</template>
