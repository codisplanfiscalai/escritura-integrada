<script setup>
import { computed, onMounted, ref } from 'vue';
import Icon from '../components/Icon.vue';
import { normalized, taxId } from '../lib/format';
import { api, loadCompanies, notify, state } from '../lib/workspace';

const selected = ref([]), baseline = ref([]), query = ref('');
const defaults = ref({ office_company_id:null, accountant_id:null });
const offices = ref([]), accountants = ref([]);
const busy = ref(false), ready = ref(false), error = ref('');
const companies = computed(() => state.companies.filter(company =>
  normalized(`${company.code} ${company.name} ${company.tax_id}`).includes(normalized(query.value))));
const dirty = computed(() => selected.value.length !== baseline.value.length
  || baseline.value.some(id => !selected.value.includes(id)));

function apply(data) {
  offices.value = data.offices;
  baseline.value = data.offices.map(office => office.company_id);
  selected.value = [...baseline.value];
  ready.value = true;
}
async function load() {
  busy.value = true;
  error.value = '';
  try {
    const data = await api('/accounting-offices/options');
    apply(data);
    defaults.value = data.defaults;
    accountants.value = data.accountants.filter(item => item.active);
  }
  catch (err) { error.value = err.message; }
  finally { busy.value = false; }
}
async function save() {
  if (busy.value || !dirty.value) return;
  busy.value = true;
  error.value = '';
  try {
    apply(await api('/accounting-offices', { method: 'PUT', body: {
      company_ids: selected.value, expected_company_ids: baseline.value,
    } }));
    notify('Escritórios contábeis atualizados.');
  } catch (err) { error.value = err.message; }
  finally { busy.value = false; }
}
async function saveDefaults() {
  busy.value = true;
  error.value = '';
  try {
    const data = await api('/accounting-offices/defaults', { method:'PUT', body:defaults.value });
    defaults.value = data.defaults;
    await loadCompanies();
    notify('Responsáveis padrão atualizados.');
  } catch (err) { error.value = err.message; }
  finally { busy.value = false; }
}
onMounted(load);
</script>

<template>
  <div class="view">
    <header class="view-heading">
      <div><h1>Escritórios contábeis</h1><p>Marque as empresas que representam escritórios contábeis.</p></div>
      <button class="button primary" type="button" :disabled="busy || !ready || !dirty" @click="save">
        <Icon name="check"/> Salvar escritórios
      </button>
    </header>
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <form v-if="ready" class="panel panel-body" @submit.prevent="saveDefaults">
      <h2>Responsáveis padrão</h2>
      <div class="form-grid">
        <label>Escritório padrão<select v-model="defaults.office_company_id" :disabled="busy">
          <option :value="null">Selecione</option>
          <option v-for="office in offices" :key="office.company_id" :value="office.company_id">{{office.name}}</option>
        </select></label>
        <label>Contador padrão<select v-model="defaults.accountant_id" :disabled="busy">
          <option :value="null">Selecione</option>
          <option v-for="item in accountants" :key="item.id" :value="item.id">{{item.name}} · {{item.crc}}</option>
        </select></label>
      </div>
      <button class="button primary" :disabled="busy">Salvar padrão</button>
    </form>
    <section class="panel">
      <div class="table-toolbar">
        <label class="search-field"><Icon name="search"/><input v-model="query" type="search"
          placeholder="Código, empresa ou CNPJ" aria-label="Filtrar empresas para escritório"></label>
        <span class="count">{{ selected.length }} selecionada(s)</span>
        <button class="button" :disabled="busy" @click="load">Recarregar</button>
      </div>
      <div class="table-scroll">
        <table>
          <thead><tr><th>Escritório</th><th>Código</th><th>Empresa</th><th>CNPJ</th></tr></thead>
          <tbody>
            <tr v-for="company in companies" :key="company.id">
              <td><input v-model="selected" type="checkbox" :value="company.id" :disabled="busy || !ready"
                :aria-label="'Selecionar ' + company.name + ' como escritório'"></td>
              <td>{{ company.code }}</td><td>{{ company.name }}</td><td class="mono">{{ taxId(company.tax_id) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="!companies.length" class="panel-body">Nenhuma empresa encontrada.</p>
    </section>
  </div>
</template>
