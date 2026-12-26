<script setup>
defineProps({ form: Object });
</script>
<template>
  <label
    >Regime projetado<select v-model="form.regime">
      <option value="">Usar cadastro ou premissa vigente</option>
      <option value="regular">Regime regular</option>
      <option value="das">Simples com IBS/CBS no DAS</option>
      <option value="simples_regular">Simples com IBS/CBS no regime regular</option>
    </select></label
  >
  <label
    v-for="[key, label] in [
      ['inside', 'Tributos por dentro / DAS'],
      ['ibs', 'IBS por fora'],
      ['cbs', 'CBS por fora'],
      ['taxable', 'Parcela tributável da operação'],
      ['expense', 'Despesas variáveis'],
      ['commission', 'Comissão'],
      ['buyer_credit', 'Crédito estimado do adquirente'],
    ].filter(([k]) => form.regime !== 'das' || !['ibs', 'cbs', 'taxable'].includes(k))"
    :key="key"
  >
    {{ label }} (%)<input
      v-model="form[key]"
      type="number"
      min="0"
      max="100"
      step="any"
      placeholder="Sem informação"
    />
  </label>
  <label>Despesa fixa por unidade (R$)<input v-model="form.fixed_expense" type="number" min="0" step="any" placeholder="Opcional; não repetir despesas variáveis" /></label>
  <label
    v-for="[key, label] in [
      ['basis', 'Base das despesas'],
      ['commission_basis', 'Base da comissão'],
    ]"
    :key="key"
  >
    {{ label
    }}<select v-model="form[key]">
      <option value="">Selecione</option>
      <option value="operation">Valor da operação</option>
      <option value="total">Total ao cliente</option>
    </select>
  </label>
</template>
