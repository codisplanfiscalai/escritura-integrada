<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { cnpj } from '../agent'
import { openReportPreview } from '../../../print/reportWindow'
const props = defineProps<{ xml: string }>(),
  page = ref(0)
const document = computed(() =>
  new DOMParser().parseFromString(props.xml, 'application/xml'),
)
function child(node: Element | null, name: string): Element | null {
  return node
    ? Array.from(node.children).find((c) => c.localName === name) || null
    : null
}
function value(node: Element | null, path: string) {
  let x = node
  for (const part of path.split('/')) x = child(x, part)
  return x?.textContent?.trim() || ''
}
function first(node: Document | Element, name: string) {
  return node.getElementsByTagNameNS('*', name).item(0)
}
const info = computed(() => {
  const doc = document.value
  return (
    [
      'infNFe',
      'infCte',
      'infCTe',
      'infNFSe',
      'infNF3e',
      'infNFCom',
      'infMDFe',
      'infEvento',
    ]
      .map((n) => first(doc, n))
      .find(Boolean) || doc.documentElement
  )
})
const malformed = computed(() => !!first(document.value, 'parsererror'))
const dps = computed(() => first(document.value, 'infDPS'))
const previewError = ref('')
const view = ref<'document' | 'xml'>('document')
const types: Record<string, string> = {
  infNFe: 'NF-e / NFC-e', infCte: 'CT-e', infCTe: 'CT-e', infNFSe: 'NFS-e',
  infNF3e: 'NF3e', infNFCom: 'NFCom', infMDFe: 'MDF-e', infEvento: 'Evento fiscal',
}
const head = computed(() => {
  const e = info.value,
    d = document.value,
    ide = child(e, 'ide')
  const emit = child(e, 'emit') || child(dps.value, 'prest'),
    dest = child(e, 'dest') || child(dps.value, 'toma')
  const participant = (el: Element | null) =>
    [value(el, 'xNome'), cnpj(value(el, 'CNPJ')) || value(el, 'CPF')]
      .filter(Boolean)
      .join(' · ')
  return [
    ['Documento', types[e.localName] || d.documentElement.localName],
    ['Modelo', value(ide, 'mod')],
    [
      'Número',
      [
        value(ide, 'nNF'),
        value(ide, 'nCT'),
        value(ide, 'nNF3e'),
        value(ide, 'nNFCom'),
        value(e, 'nNFSe'),
        value(ide, 'nMDF'),
      ].find(Boolean),
    ],
    ['Série', value(ide, 'serie')],
    [
      'Emissão',
      value(ide, 'dhEmi') || value(ide, 'dEmi') || value(dps.value, 'dhEmi'),
    ],
    [dps.value ? 'Prestador' : 'Emitente', participant(emit)],
    ['Competência do serviço', value(dps.value, 'dCompet')],
    [dps.value ? 'Tomador' : 'Destinatário', participant(dest)],
    ['Chave', e.getAttribute('Id') || value(e, 'chNFe') || value(e, 'chCTe')],
    ['Protocolo', first(d, 'nProt')?.textContent?.trim()],
    ['Situação no XML (cStat)', first(d, 'cStat')?.textContent?.trim()],
    [
      'Total do documento',
      value(e, 'total/ICMSTot/vNF') ||
        value(e, 'vPrest/vTPrest') || value(e, 'total/vNF') || value(e, 'tot/vNF') ||
        value(e, 'valores/vLiq') || value(e, 'tot/vCarga'),
    ],
    ['Valor bruto do serviço', value(dps.value, 'valores/vServPrest/vServ')],
    ['Valor líquido da NFS-e', value(e, 'valores/vLiq')],
    ['Descrição do serviço', value(dps.value, 'serv/cServ/xDescServ')],
  ].filter((row) => row[1])
})
const items = computed(() =>
  Array.from(info.value.children)
    .filter((e) => e.localName === 'det')
    .map((det, i) => {
      const p = child(det, 'prod') || child(det, 'detItem') || det
      return {
        i: det.getAttribute('nItem') || String(i + 1),
        code: value(p, 'cProd'),
        name: value(p, 'xProd') || value(p, 'xItem'),
        cfop: value(p, 'CFOP'),
        qty: value(p, 'qCom') || value(p, 'qFaturada'),
        unit: value(p, 'uCom') || value(p, 'uMed'),
        price: value(p, 'vUnCom') || value(p, 'vItem'),
        total: value(p, 'vProd') || value(p, 'vItem'),
      }
    }),
)
const sliced = computed(() =>
  items.value.slice(page.value * 50, (page.value + 1) * 50),
)
function escape(value: string) {
  return value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;')
}
async function printDocument() {
  previewError.value = ''
  const fields = head.value.map(([label, content]) => '<tr><th>' + escape(String(label)) +
    '</th><td>' + escape(String(content)) + '</td></tr>').join('')
  const products = items.value.map(item => [item.i, item.code + ' ' + item.name, item.cfop, item.qty + ' ' + item.unit, item.price, item.total]
    .map(cell => '<td>' + escape(cell) + '</td>').join('')).map(row => '<tr>' + row + '</tr>').join('')
  const table = products ? '<h2>Itens</h2><table><thead><tr><th>Item</th><th>Descrição</th><th>CFOP</th><th>Quantidade</th><th>Unitário</th><th>Total</th></tr></thead><tbody>' + products + '</tbody></table>' : ''
  const html = '<article><h1>Conferência de documento fiscal</h1><p>Dados extraídos do XML original.</p><table>' + fields +
    '</table>' + table + '</article><style>article{font:12px system-ui;color:#172033}table{width:100%;border-collapse:collapse}th,td{padding:5px;text-align:left;border:1px solid #ccd3da;white-space:normal;overflow-wrap:anywhere}tr{break-inside:avoid}</style>'
  try { await openReportPreview(html, 'Conferência de documento fiscal') }
  catch (err) { previewError.value = String(err) }
}
watch(
  () => props.xml,
  () => { page.value = 0; view.value = 'document'; previewError.value = '' },
)
</script>
<template>
  <article class="sync-print-doc">
    <p v-if="malformed" role="alert">XML malformado. Confira o conteúdo original.</p>
    <nav class="sync-tabs" aria-label="Visualização do documento">
      <button class="secondary" type="button" :aria-pressed="view === 'document'" @click="view = 'document'">Dados fiscais</button>
      <button class="secondary" type="button" :aria-pressed="view === 'xml'" @click="view = 'xml'">XML original</button>
      <button v-if="!malformed" class="secondary" type="button" @click="printDocument">Prévia de impressão</button>
    </nav>
    <p v-if="previewError" role="alert">{{ previewError }}</p>
    <pre v-if="view === 'xml'">{{ xml }}</pre>
    <template v-else-if="!malformed">
    <dl class="sync-kv">
      <template v-for="[label, content] in head" :key="String(label)"
        ><dt>{{ label }}</dt>
        <dd>{{ content }}</dd></template
      >
    </dl>
    <template v-if="items.length"
      ><h3>Itens do documento</h3>
      <table class="sync-table">
        <thead>
          <tr>
            <th>Item</th>
            <th>Código e descrição</th>
            <th>CFOP</th>
            <th>Quantidade</th>
            <th>Unitário declarado</th>
            <th>Total declarado</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(it, index) in sliced" :key="index">
            <td>{{ it.i }}</td>
            <td>{{ it.code }} {{ it.name }}</td>
            <td>{{ it.cfop }}</td>
            <td>{{ it.qty }} {{ it.unit }}</td>
            <td>{{ it.price }}</td>
            <td>{{ it.total }}</td>
          </tr>
        </tbody>
      </table>
      <div v-if="items.length > 50">
        <button class="secondary" :disabled="!page" @click="page--">
          Anterior
        </button>
        {{ page + 1 }} / {{ Math.ceil(items.length / 50) }}
        <button
          class="secondary"
          :disabled="(page + 1) * 50 >= items.length"
          @click="page++"
        >
          Próxima
        </button>
      </div></template
    >
    </template>
  </article>
</template>
