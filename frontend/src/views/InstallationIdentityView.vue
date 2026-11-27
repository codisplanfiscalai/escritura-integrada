<script setup>
import { reactive, ref, computed, onMounted } from 'vue';
import { api, notify, state } from '../lib/workspace.js';
import { identity, applyIdentity, loadIdentity } from '../lib/installation-identity.js';

const props=defineProps({openSection:{type:Function,required:true},openMfa:{type:Function,required:true}});
const selected=ref('identity'), busy=ref(false), loaded=ref(false), error=ref('');
const form=reactive({});
const fields=['revision','display_name','short_name','footer_name','footer_line','primary','secondary','font'];
const license=ref(false);
const assets=computed(()=>[
 {id:'logo',label:'Logotipo principal',exists:identity.logo},
 {id:'logo-dark',label:'Logotipo para fundo escuro',exists:identity.logo_dark},
 {id:'icon',label:'Ícone do aplicativo / PWA',exists:identity.icon},
 {id:'font',label:'Fonte personalizada',exists:identity.font_available}
]);
const fontNames={system:'Fonte do sistema',arial:'Arial',verdana:'Verdana',georgia:'Georgia',times:'Times New Roman',custom:'WOFF2 carregada'};
const demo=computed(()=>Boolean(state.session?.demo));
function current(){ fields.forEach(k=>form[k]=identity[k]); }
onMounted(async()=>{ try{await loadIdentity();current();loaded.value=true;}catch(e){error.value=e.message;} });
async function run(fn){
 if(busy.value)return;
 busy.value=true;error.value='';
 try { applyIdentity(await fn());current();notify('Registro da instalação atualizado.'); }
 catch(e){error.value=e.message;}
 finally {busy.value=false;}
}
function save(){ void run(()=>api('/system/installation-identity',{method:'PUT',body:{...form}})); }
function upload(kind,event){
 const f=event.target.files?.[0]; event.target.value='';
 if(!f)return;
 if(f.size>1024*1024){error.value='Arquivo acima de 1 MiB.';return;}
 const data=new FormData();data.append('file',f);
 void run(()=>api('/system/installation-identity/assets/'+kind+'?revision='+identity.revision+'&license_confirmed='+Boolean(license.value),{method:'POST',body:data}));
}
function remove(kind){
 if(!window.confirm('Remover este arquivo da marca?'))return;
 void run(()=>api('/system/installation-identity/assets/'+kind+'?revision='+identity.revision,{method:'DELETE'}));
}
</script>

<template>
 <div class="view installation-view">
  <div class="view-heading"><div><div class="eyebrow">SISTEMA</div><h1>Registro do sistema</h1><p>Identificação e aparência globais da instalação, independentes da empresa ativa.</p></div></div>
  <div class="actions installation-tabs" aria-label="Configurações da instalação">
   <button type="button" class="button" :class="{primary:selected==='identity'}" @click="selected='identity'">Identidade visual</button>
   <button type="button" class="button" :class="{primary:selected==='access'}" @click="selected='access'">Usuários, perfis e segurança</button>
  </div>
  <section v-if="selected==='access'" class="panel">
   <div class="panel-heading"><div><h2>Acessos da instalação</h2><p>Use os controles de usuários e grupos que já existem no Escriture.</p></div></div>
   <div class="panel-body">
    <div class="actions installation-tabs">
     <button class="button" type="button" @click="props.openSection('users')">Usuários e acessos</button>
     <button class="button" type="button" @click="props.openSection('groups')">Grupos e permissões</button>
     <button v-if="!demo" class="button" type="button" @click="props.openMfa()">Meu 2FA</button>
    </div>
    <p class="field-help"><b>Autenticação em duas etapas (2FA):</b> opcional por conta. A publicação da identidade não altera login, senhas ou sessões.</p>
   </div>
  </section>
  <div v-else>
   <div v-if="error" role="alert" class="message error">{{error}}</div>
   <p v-if="demo" class="message info">A demonstração permite visualizar, mas não publicar mudanças.</p>
   <div v-if="loaded" class="identity-grid">
    <form class="panel" @submit.prevent="save">
     <div class="panel-heading"><div><h2>Identificação da instalação</h2><p>Sem nome de organização fixo. Se o rodapé ficar vazio, usa o nome do aplicativo.</p></div></div>
     <div class="panel-body identity-fields">
      <label>Nome do aplicativo<input v-model.trim="form.display_name" required maxlength="90"></label>
      <label>Nome curto para PWA<input v-model.trim="form.short_name" required maxlength="24"></label>
      <label>Nome no rodapé da sidebar<input v-model.trim="form.footer_name" maxlength="90" :placeholder="form.display_name"></label>
      <label>Subtítulo no rodapé<input v-model.trim="form.footer_line" maxlength="100" placeholder="Opcional"></label>
      <div class="identity-colors">
       <label>Cor primária<input v-model="form.primary" type="color"></label>
       <label>Cor secundária<input v-model="form.secondary" type="color"></label>
      </div>
      <label>Tipografia<select v-model="form.font" aria-label="Tipografia"><option v-for="(name,key) in fontNames" :key="key" :value="key" :disabled="key==='custom'&&!identity.font_available">{{name}}</option></select></label>
      <div class="identity-sample" :style="{'--sample-color':form.primary}"><strong>{{form.footer_name||form.display_name}}</strong><small v-if="form.footer_line">{{form.footer_line}}</small></div>
      <p class="field-help">Nome, rodapé e marca são exibidos aos visitantes. Não inclua CNPJ, segredos ou informações que não devam ser públicas.</p>
      <div class="actions"><button type="button" class="button" @click="current">Descartar edição</button><button class="button primary" :disabled="busy||demo">Salvar identidade</button></div>
     </div>
    </form>
    <section class="panel">
     <div class="panel-heading"><div><h2>Logotipos, ícone e fonte</h2><p>PNG, JPEG ou WebP; até 1 MiB. Para ícone, use uma imagem quadrada de 192 px ou maior.</p></div></div>
     <div class="panel-body identity-fields">
      <p class="field-help">Enviar ou remover um arquivo publica a alteração imediatamente. Salve edições de texto antes de trocar arquivos.</p>
      <div v-for="a in assets" :key="a.id" class="identity-asset">
       <label>{{a.label}}<input type="file" :accept="a.id==='font'?'.woff2':'image/png,image/jpeg,image/webp'" :disabled="busy||demo||(a.id==='font'&&!license)" @change="upload(a.id,$event)"></label>
       <img v-if="a.exists&&a.id!=='font'" :src="a.exists" :class="{dark:a.id==='logo-dark'}" alt="">
       <button v-if="a.exists" type="button" class="button small" :disabled="busy||demo" @click="remove(a.id)">Remover {{a.label.toLowerCase()}}</button>
      </div>
      <label class="identity-license"><input v-model="license" type="checkbox" :disabled="demo">Tenho autorização para publicar esta fonte WOFF2.</label>
     </div>
    </section>
   </div>
  </div>
 </div>
</template>

<style scoped>
.installation-tabs{justify-content:flex-start;flex-wrap:wrap;margin-bottom:14px}
.identity-grid{display:grid;grid-template-columns:1.2fr 1fr;gap:14px}
.identity-fields{display:grid;gap:12px}
.identity-colors{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.identity-colors input{height:39px;padding:3px}
.identity-asset{display:grid;gap:6px;border-bottom:1px solid var(--line);padding-bottom:10px;min-width:0}
.identity-asset input{max-width:100%}
.identity-asset img{max-width:170px;max-height:45px;object-fit:contain;padding:3px}
.identity-asset img.dark{background:#0b1b29}
.identity-asset button{justify-self:start}
.identity-license{flex-direction:row;align-items:start}
.identity-sample{display:grid;padding:10px 13px;border:1px solid var(--line);border-left:4px solid var(--sample-color);border-radius:7px}
.identity-sample small{color:var(--muted)}
@media(max-width:840px){.identity-grid{grid-template-columns:1fr}}
</style>
