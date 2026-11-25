<script setup lang="ts">
import { computed, onDeactivated, ref, watch } from "vue";
import { invoke, snapshot } from "../agent";
import BaseSectionCard from "../../../components/base/BaseSectionCard.vue";
import DocumentPreview from "./DocumentPreview.vue";

const props = defineProps<{ sha?: string }>();
type Inspection = {
  name: string; sha?: string; kind: string; size?: number; notice?: string;
  xml?: string; structure?: { root: string; namespace: string; version: string; elements: number; groups: Record<string, number> };
  records?: Record<string, number>; invalid_lines?: number;
  members?: { position: number; name: string; size?: number; kind?: string; state?: string }[];
};
const chosen = ref<File | null>(null);
const result = ref<Inspection | null>(null);
const member = ref<number | null>(null);
const error = ref("");
const busy = ref(false);
const authorized = computed(() => snapshot.value?.local_analytics === true);
const available = computed(() => Boolean(snapshot.value?.config) && (!props.sha || authorized.value));
let generation = 0;
function content(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.onerror = () => reject(new Error("Falha na leitura do arquivo selecionado."));
    reader.readAsDataURL(file);
  });
}
async function inspect(position: number | null = null) {
  const sequence = ++generation;
  busy.value = false;
  error.value = "";
  result.value = null;
  member.value = position;
  if (!available.value || (!chosen.value && !props.sha)) return;
  busy.value = true;
  try {
    const args: Record<string, unknown> = { member: position };
    if (props.sha) args.sha = props.sha;
    else if (chosen.value) {
      if (!chosen.value.size || chosen.value.size > 8 * 1024 * 1024) throw new Error("Selecione um arquivo de até 8 MiB com conteúdo.");
      args.name = chosen.value.name;
      args.content = await content(chosen.value);
    }
    if (generation !== sequence) return;
    const data = await invoke<Inspection>("inspect_file", args);
    if (sequence === generation && available.value) result.value = data;
  } catch (err) {
    if (sequence === generation) error.value = String(err);
  } finally {
    if (sequence === generation) busy.value = false;
  }
}
function select(event: Event) {
  chosen.value = (event.target as HTMLInputElement).files?.item(0) ?? null;
  void inspect();
}
onDeactivated(() => { generation++; chosen.value = null; result.value = null; member.value = null; error.value = ""; });
watch([() => props.sha, available, authorized], () => {
  chosen.value = null;
  void inspect();
}, { immediate: true });
</script>
<template>
  <BaseSectionCard title="Prévia do arquivo" class="sync-module">
    <p v-if="!available" role="status">{{ snapshot?.config ? 'A empresa precisa liberar a visualização documental para consultar o conteúdo da fila.' : 'Vincule esta instalação no cadastro da empresa para conferir os arquivos.' }}</p>
    <template v-else>
      <label v-if="!sha" class="field">Analisar arquivo local
        <input type="file" @change="select" />
        <small>A prévia lê a cópia selecionada sem enviá-la ou incluí-la na fila.</small>
      </label>
      <button v-if="member !== null" class="secondary" @click="inspect()">Voltar ao conteúdo do ZIP</button>
      <p v-if="busy" role="status">Analisando arquivo…</p>
      <p v-if="error" role="alert" class="alert error">{{ error }}</p>
      <template v-if="result">
        <dl class="sync-kv">
          <dt>Arquivo</dt><dd>{{ result.name }}</dd>
          <dt>Conteúdo identificado</dt><dd>{{ result.kind || 'Sem identificação' }}</dd>
          <template v-if="result.size != null"><dt>Tamanho</dt><dd>{{ result.size.toLocaleString('pt-BR') }} bytes</dd></template>
          <template v-if="result.sha"><dt>SHA-256</dt><dd>{{ result.sha }}</dd></template>
          <template v-if="result.structure">
            <dt>Raiz do XML</dt><dd>{{ result.structure.root }}</dd>
            <dt>Namespace</dt><dd>{{ result.structure.namespace || 'Ausente' }}</dd>
            <dt>Versão declarada</dt><dd>{{ result.structure.version || 'Ausente' }}</dd>
            <dt>Elementos</dt><dd>{{ result.structure.elements }}</dd>
            <dt>Grupos na raiz</dt><dd>{{ Object.entries(result.structure.groups).map(([tag, n]) => tag + ' (' + n + ')').join(', ') || 'Sem grupos' }}</dd>
          </template>
        </dl>
        <p v-if="result.notice" role="status">{{ result.notice }}</p>
        <div v-if="result.members?.length" class="table-wrap"><table class="data-table">
          <thead><tr><th>Membro</th><th>Tamanho ou situação</th><th></th></tr></thead>
          <tbody><tr v-for="entry in result.members" :key="entry.position">
            <td>{{ entry.name }}</td><td>{{ entry.size == null ? entry.state : entry.size.toLocaleString('pt-BR') + ' bytes' }}</td>
            <td><button type="button" class="secondary" @click="inspect(entry.position)">Conferir</button></td>
          </tr></tbody>
        </table></div>
        <div v-if="result.records" class="table-wrap"><table class="data-table">
          <thead><tr><th>Registro SPED</th><th>Quantidade</th></tr></thead>
          <tbody><tr v-for="(count, code) in result.records" :key="code"><td>{{ code }}</td><td>{{ count }}</td></tr></tbody>
        </table><p v-if="result.invalid_lines">Linhas sem identificação de registro: {{ result.invalid_lines }}</p></div>
        <DocumentPreview v-if="result.xml" :xml="result.xml" />
      </template>
    </template>
  </BaseSectionCard>
</template>
