<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { cnpj } from '../services/agent'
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
      'infEvento',
    ]
      .map((n) => first(doc, n))
      .find(Boolean) || doc.documentElement
  )
})
const dps = computed(() => first(document.value, 'infDPS'))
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
    ['Documento', d.documentElement.localName],
    [
      'Número',
      [
        value(ide, 'nNF'),
        value(ide, 'nCT'),
        value(ide, 'nNF3e'),
        value(ide, 'nNFCom'),
        value(e, 'nNFSe'),
      ].find(Boolean),
    ],
    ['Série', value(ide, 'serie')],
    [
      'Emissão',
      value(ide, 'dhEmi') || value(ide, 'dEmi') || value(dps.value, 'dhEmi'),
    ],
    ['Emitente', participant(emit)],
    ['Destinatário ou tomador', participant(dest)],
    ['Chave', e.getAttribute('Id') || value(e, 'chNFe') || value(e, 'chCTe')],
    ['Protocolo', first(d, 'nProt')?.textContent],
    [
      'Total do documento',
      value(e, 'total/ICMSTot/vNF') ||
        value(e, 'vPrest/vTPrest') ||
        value(e, 'valores/vLiq'),
    ],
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
        total: value(p, 'vProd') || value(p, 'vItem'),
      }
    }),
)
const sliced = computed(() =>
  items.value.slice(page.value * 50, (page.value + 1) * 50),
)
watch(
  () => props.xml,
  () => (page.value = 0),
)
</script>
<template>
  <article class="sync-print-doc">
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
            <th>Total declarado</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(it, index) in sliced" :key="index">
            <td>{{ it.i }}</td>
            <td>{{ it.code }} {{ it.name }}</td>
            <td>{{ it.cfop }}</td>
            <td>{{ it.qty }} {{ it.unit }}</td>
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
    <details>
      <summary>Ver XML original</summary>
      <pre>{{ xml }}</pre>
    </details>
  </article>
</template>
