<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DocumentPreview from '../components/DocumentPreview.vue'
import BasePage from '../../../components/base/BasePage.vue'
import BaseSectionCard from '../../../components/base/BaseSectionCard.vue'
import { date, invoke, cnpj, snapshot } from '../agent'
const props = defineProps<{ analysis: boolean }>(),
  now = new Date()
const period = ref(
  String(now.getFullYear()) + '-' + String(now.getMonth() + 1).padStart(2, '0'),
)
type Doc = {
  sha: string
  key: string
  number: string
  model: string
  direction: string
  cbs: string | null
  ibs: string | null
  reason: string
}
type Metric = {
  direction: string
  count: number
  cbs: string | null
  ibs: string | null
  missing_ibs: number
  missing_cbs: number
}
type Row = {
  source: string
  status: string
  files: number
  bytes: number
  last: number | null
}
const report = ref<{ rows: Row[] }>({ rows: [] }),
  analysisData = ref<{
    rows: Doc[]
    metrics: Metric[]
    difference: { cbs: string | null; ibs: string | null }
    excluded: number
  } | null>(null)
const detail = ref<{
    xml: string
    document: { model: string; number: string; period: string; issuer: string }
  } | null>(null),
  error = ref(''),
  busy = ref(false),
  search = ref(''),
  page = ref(1)
const filtered = computed(
  () =>
    analysisData.value?.rows.filter((d) =>
      (d.key + ' ' + d.number).includes(search.value),
    ) || [],
)
const slice = computed(() =>
  filtered.value.slice((page.value - 1) * 50, page.value * 50),
)
let version = 0
function money(cents: string | null) {
  if (cents === null) return 'Sem valor declarado'
  const signed = BigInt(cents),
    value = signed < 0n ? -signed : signed
  return (
    (signed < 0n ? '−R$ ' : 'R$ ') +
    (value / 100n).toLocaleString('pt-BR') +
    ',' +
    (value % 100n).toString().padStart(2, '0')
  )
}
async function load() {
  const v = ++version
  busy.value = true
  error.value = ''
  detail.value = null
  report.value = { rows: [] }
  analysisData.value = null
  page.value = 1
  try {
    if (props.analysis) {
      const data = await invoke<NonNullable<typeof analysisData.value>>(
        'local_report',
        { period: period.value, analysis: true },
      )
      if (v === version) analysisData.value = data
    } else {
      const data = await invoke<typeof report.value>('local_report', {
        period: period.value,
        analysis: false,
      })
      if (v === version) report.value = data
    }
  } catch (e) {
    if (v === version) error.value = String(e)
  } finally {
    if (v === version) busy.value = false
  }
}
async function open(sha: string) {
  const v = version
  try {
    const d = await invoke<typeof detail.value>('local_report', {
      period: period.value,
      analysis: true,
      document: sha,
    })
    if (v === version) detail.value = d
  } catch (e) {
    error.value = String(e)
  }
}
function print() {
  window.print()
}
function csv() {
  const body = [
    ['Origem', 'Situação', 'Arquivos', 'Bytes', 'Último recibo'],
    ...report.value.rows.map((r) => [
      r.source,
      r.status,
      r.files,
      r.bytes,
      date(r.last),
    ]),
  ]
  const url = URL.createObjectURL(
    new Blob(
      [
        '\uFEFF' +
          body
            .map((r) =>
              r.map((c) => '"' + String(c).replace(/"/g, '""') + '"').join(';'),
            )
            .join('\r\n'),
      ],
      { type: 'text/csv;charset=utf-8' },
    ),
  )
  const a = document.createElement('a')
  a.href = url
  a.download = 'sincronizacao-' + period.value + '.csv'
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 3000)
}
watch(
  () => [props.analysis, period.value, snapshot.value?.local_analytics],
  load,
  { immediate: true },
)
watch(search, () => (page.value = 1))
</script>
<template>
  <BasePage class="sync-module"
    :title="
      analysis ? 'Apuração documental local' : 'Relatórios de sincronização'
    "
    eyebrow="Sincronização"
    icon="docs"
  >
    <div class="card sync-controls">
      <label
        >{{ analysis ? 'Competência do documento' : 'Mês de recebimento local'
        }}<input v-model="period" type="month" /></label
      ><button class="secondary" :disabled="busy" @click="load">
        Atualizar</button
      ><button
        v-if="!analysis"
        class="secondary"
        :disabled="!report.rows.length"
        @click="csv"
      >
        Exportar CSV</button
      ><button class="secondary" @click="print">Imprimir</button>
    </div>
    <p v-if="error" role="alert" class="sync-feedback error">{{ error }}</p>
    <template v-if="analysis && analysisData"
      ><p>
        Estabelecimento {{ cnpj(snapshot?.config?.est || '') }} · Totais
        declarados nos XMLs de emissão normal coletados nesta instalação. A
        diferença entre entradas e saídas não determina crédito nem saldo
        oficial.
      </p>
      <div class="sync-metrics">
        <BaseSectionCard
          v-for="m in analysisData.metrics"
          :key="m.direction"
          :title="m.direction"
          ><p>{{ m.count }} documentos considerados</p>
          <dl class="sync-kv">
            <dt>CBS declarada</dt>
            <dd>{{ money(m.cbs) }}</dd>
            <dt>IBS declarado</dt>
            <dd>{{ money(m.ibs) }}</dd>
          </dl>
          <small v-if="m.missing_cbs || m.missing_ibs"
            >Cobertura parcial · {{ m.missing_cbs }} sem CBS e
            {{ m.missing_ibs }} sem IBS.</small
          ></BaseSectionCard
        >
      </div>
      <BaseSectionCard title="Diferença documental · saídas menos entradas">
        <dl class="sync-kv">
          <dt>CBS</dt>
          <dd>
            {{
              analysisData.difference.cbs === null
                ? 'Dados insuficientes'
                : money(analysisData.difference.cbs)
            }}
          </dd>
          <dt>IBS</dt>
          <dd>
            {{
              analysisData.difference.ibs === null
                ? 'Dados insuficientes'
                : money(analysisData.difference.ibs)
            }}
          </dd>
        </dl> </BaseSectionCard
      ><BaseSectionCard title="Documentos da competência"
        ><label>Pesquisar por número ou chave<input v-model="search" /></label>
        <p v-if="analysisData.excluded">
          {{ analysisData.excluded }} documento(s) excluído(s) dos totais.
          Confira o motivo na tabela.
        </p>
        <table class="sync-table">
          <thead>
            <tr>
              <th>Documento</th>
              <th>Operação</th>
              <th>CBS</th>
              <th>IBS</th>
              <th>Situação</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="d in slice" :key="d.key">
              <td>{{ d.model }} · {{ d.number || d.key }}</td>
              <td>{{ d.direction }}</td>
              <td>{{ money(d.cbs) }}</td>
              <td>{{ money(d.ibs) }}</td>
              <td>{{ d.reason || 'Considerado' }}</td>
              <td>
                <button class="secondary" @click="open(d.sha)">
                  Visualizar XML
                </button>
              </td>
            </tr>
            <tr v-if="!slice.length">
              <td colspan="6">Sem documentos para esta competência.</td>
            </tr>
          </tbody>
        </table>
        <button class="secondary" :disabled="page <= 1" @click="page--">
          Anterior
        </button>
        {{ page }}
        <button
          class="secondary"
          :disabled="page * 50 >= filtered.length"
          @click="page++"
        >
          Próxima
        </button></BaseSectionCard
      >
      <BaseSectionCard v-if="detail" title="Visualização do documento"
        ><DocumentPreview :xml="detail.xml" />

        <button class="secondary" @click="detail = null">
          Fechar
        </button></BaseSectionCard
      > </template
    ><BaseSectionCard v-else-if="!analysis" title="Recebimento e entrega"
      ><table class="sync-table">
        <thead>
          <tr>
            <th>Origem da primeira coleta</th>
            <th>Situação</th>
            <th>Arquivos distintos</th>
            <th>Bytes</th>
            <th>Último recibo</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in report.rows" :key="r.source + r.status">
            <td>{{ r.source }}</td>
            <td>{{ r.status }}</td>
            <td>{{ r.files }}</td>
            <td>{{ r.bytes.toLocaleString('pt-BR') }}</td>
            <td>{{ date(r.last) }}</td>
          </tr>
          <tr v-if="!report.rows.length">
            <td colspan="5">Nenhum arquivo no período.</td>
          </tr>
        </tbody>
      </table></BaseSectionCard
    >
  </BasePage>
</template>
