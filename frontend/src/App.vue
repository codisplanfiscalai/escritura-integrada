<script setup>
import {ref,computed,onMounted,onUnmounted,watch,defineAsyncComponent,nextTick} from 'vue';
import {version as applicationVersion} from '../package.json';
import PwaInstall from './components/PwaInstall.vue';
import AccountMfa from './components/AccountMfa.vue';
import InstallationBrand from './components/InstallationBrand.vue';
import AssistantLauncher from './components/AssistantLauncher.vue';
import AssistantLoadError from './components/AssistantLoadError.vue';

import {identity,loadIdentity} from './lib/installation-identity.js';
import WorkspaceTabs from './components/WorkspaceTabs.vue';
import WorkspaceContext from './components/WorkspaceContext.vue';
import {OVERVIEW_TAB_ID,removeWorkspaceTab} from './lib/workspace-tabs.js';
import Icon from './components/Icon.vue';import BaseModal from './components/BaseModal.vue';import EmptyState from './components/EmptyState.vue';

import {prepareAssistedOverview} from './lib/assisted-overview';

import {needsCertificateAttention} from './lib/certificates';

import DashboardView from './views/DashboardView.vue';

import {state,company,api,refreshSession,activate,notify,answer,ask,can,moduleNames} from './lib/workspace';import {taxId,normalized} from './lib/format';
const AssistantCorePanel = defineAsyncComponent({loader:()=>import('./components/AssistantOperatorPanel.vue'),errorComponent:AssistantLoadError,timeout:30000});
const AssistantSettingsView = defineAsyncComponent(() => import('./views/AssistantSettingsView.vue'));
const assistantOpen = ref(false), workspaceContext = ref(null);
const assistantLocked = computed(() => !!state.editor || !!state.confirm || state.contextBusy);
const assistantAvailable = computed(() => Boolean(state.companyId));
watch([() => state.session?.user?.id, () => state.companyId, () => state.period, () => state.module, () => state.contextPreferences.month, assistantLocked], () => { assistantOpen.value = false; });
async function chooseAssistantContext() {
  assistantOpen.value = false;
  await nextTick();
  workspaceContext.value?.open();
}

const InstallationIdentityView = defineAsyncComponent(() => import('./views/InstallationIdentityView.vue'));
const AssessmentsView = defineAsyncComponent(() => import('./views/AssessmentsView.vue'));
const ProsoftView = defineAsyncComponent(() => import('./views/ProsoftView.vue'));
const UsersView = defineAsyncComponent(() => import('./views/UsersView.vue'));
const AssistedView = defineAsyncComponent(() => import('./views/AssistedView.vue'));
const StorageView = defineAsyncComponent(() => import('./views/StorageView.vue'));
const BackupsView = defineAsyncComponent(() => import('./views/BackupsView.vue'));
const DownloadsView = defineAsyncComponent(() => import('./views/DownloadsView.vue'));
const DockerUpdatesView = defineAsyncComponent(() => import('./views/DockerUpdatesView.vue'));
const GlobalPlansView = defineAsyncComponent(() => import('./views/GlobalPlansView.vue'));
const AccountingOfficesView = defineAsyncComponent(() => import('./views/AccountingOfficesView.vue'));
const CfopView = defineAsyncComponent(() => import('./views/CfopView.vue'));
const AuditorView = defineAsyncComponent(() => import('./views/AuditorView.vue'));
const ModuleImportView = defineAsyncComponent(() => import('./views/ModuleImportView.vue'));
const DfeView = defineAsyncComponent(() => import('./views/DfeView.vue'));
const SpedWorkspaceView = defineAsyncComponent(() => import('./views/SpedWorkspaceView.vue'));
const NfseNationalView = defineAsyncComponent(() => import('./views/NfseNationalView.vue'));
const GroupsView = defineAsyncComponent(() => import('./views/GroupsView.vue'));
const MastersView = defineAsyncComponent(() => import('./views/MastersView.vue'));
const SharedRegistrationsView = defineAsyncComponent(() => import('./views/SharedRegistrationsView.vue'));
const CompaniesView = defineAsyncComponent(() => import('./views/CompaniesView.vue'));
const JournalView = defineAsyncComponent(() => import('./views/JournalView.vue'));
const FiscalSalesAccountingView = defineAsyncComponent(() => import('./views/FiscalSalesAccountingView.vue'));
const DocumentsView = defineAsyncComponent(() => import('./views/DocumentsView.vue'));
const FinanceView = defineAsyncComponent(() => import('./views/FinanceView.vue'));
const ImportView = defineAsyncComponent(() => import('./views/ImportView.vue'));
const ReconcileView = defineAsyncComponent(() => import('./views/ReconcileView.vue'));
const ProductAnalysisView = defineAsyncComponent(() => import('./views/ProductAnalysisView.vue'));
const ReportsView = defineAsyncComponent(() => import('./views/ReportsView.vue'));
const SettingsView = defineAsyncComponent(() => import('./views/SettingsView.vue'));
const PeriodsView = defineAsyncComponent(() => import('./views/PeriodsView.vue'));
const PostgresManagerView = defineAsyncComponent(() => import('./views/PostgresManagerView.vue'));
const MinioAdministrationView = defineAsyncComponent(() => import('./views/MinioAdministrationView.vue'));
const SqliteManagerView = defineAsyncComponent(() => import('./views/SqliteManagerView.vue'));
const LocalStorageManagerView = defineAsyncComponent(() => import('./views/LocalStorageManagerView.vue'));
const NfceBahiaView = defineAsyncComponent(() => import('./views/NfceBahiaView.vue'));
const NFStockView = defineAsyncComponent(() => import('./views/NFStockView.vue'));
const CertificatesView = defineAsyncComponent(() => import('./views/CertificatesView.vue'));
const FederalView = defineAsyncComponent(() => import('./views/FederalView.vue'));

const menus=[
{id:'dashboard',label:'Visão geral',icon:'dashboard',component:DashboardView,module:null},
{id:'documents',label:'Escrituração e documentos',icon:'documents',component:DocumentsView,module:'fiscal',routine:'fiscal.documents'},
{id:'sales-accounting',label:'Integração Contábil',icon:'journal',component:FiscalSalesAccountingView,module:'fiscal',routine:'fiscal.documents'},
{id:'nfstock',label:'NF-Stock',icon:'download',component:NFStockView,module:'integrations',routine:'system.integrations'},
{id:'dfe',label:'DF-e',icon:'download',component:DfeView,module:'fiscal',routine:'fiscal.imports'},
{id:'nfce-ba',label:'NFC-e BA / SVRS',icon:'download',component:NfceBahiaView,module:'fiscal',routine:'fiscal.imports'},
{id:'nfse-national',label:'NFS-e Nacional',icon:'download',component:NfseNationalView,module:'fiscal',routine:'fiscal.imports'},
{id:'sped-generator',label:'SPED',icon:'book',component:SpedWorkspaceView,module:'fiscal',routine:'fiscal.documents',props:{area:'fiscal'}},
{id:'imports',label:'Importações fiscais',icon:'import',component:ImportView,module:'fiscal',routine:'fiscal.imports'},
{id:'companies',label:'Empresas',icon:'building',component:CompaniesView,module:'registrations'},
{id:'third-parties',label:'Terceiros',icon:'building',component:SharedRegistrationsView,module:'registrations',routine:'fiscal.shared_parties',props:{kind:'third-party'}},
{id:'accounting-offices',label:'Escritórios contábeis',icon:'building',component:AccountingOfficesView,module:'registrations',admin:true},
{id:'accountants',label:'Contadores',icon:'building',component:SharedRegistrationsView,module:'registrations',routine:'accounting.accountants',props:{kind:'accountant'}},
{id:'local-parties',label:'Vínculos locais de terceiros',icon:'building',component:MastersView,module:'registrations',routine:'fiscal.masters',props:{area:'parties'}},
{id:'masters',label:'Produtos e serviços',icon:'building',component:MastersView,module:'fiscal',routine:'fiscal.masters',props:{area:'fiscal'}},
{id:'catalogs',label:'Classificações fiscais',icon:'book',component:SettingsView,module:'fiscal',routine:'fiscal.masters',props:{initialSection:'catalogs'}},
{id:'cfop',label:'CFOP e associações',icon:'book',component:CfopView,module:'fiscal',routine:'fiscal.masters'},
{id:'settings',label:'Parametrizações fiscais',icon:'settings',component:SettingsView,module:'fiscal',routine:'fiscal.parameters',props:{initialSection:'rules'}},
{id:'federal-services',label:'Guias e certidões',icon:'filecheck',component:FederalView,module:'fiscal',group:'federal',routine:'fiscal.assessments'},
{id:'assisted',label:'Apuração assistida',icon:'reports',component:AssistedView,module:'fiscal',routine:'fiscal.assessments'},
{id:'assessments',label:'Apurações e ajustes',icon:'reports',component:AssessmentsView,module:'fiscal',routine:'fiscal.assessments'},
{id:'product-analysis',label:'Painel de precificação',icon:'dashboard',component:ProductAnalysisView,module:'fiscal',group:'pricing',routine:'fiscal.product_analysis',props:{section:'dashboard'}},
{id:'pricing-purchases',label:'Compras e vendas',icon:'basket',component:ProductAnalysisView,module:'fiscal',group:'pricing',routine:'fiscal.product_analysis',props:{section:'purchases'}},
{id:'pricing-margins',label:'Margens por produto',icon:'percent',component:ProductAnalysisView,module:'fiscal',group:'pricing',routine:'fiscal.product_analysis',props:{section:'margins'}},
{id:'pricing-projection',label:'Formação de preço',icon:'calculator',component:ProductAnalysisView,module:'fiscal',group:'pricing',routine:'fiscal.product_analysis',props:{section:'projection'}},
{id:'pricing-curve',label:'Curva ABCD de margem',icon:'reports',component:ProductAnalysisView,module:'fiscal',group:'pricing',routine:'fiscal.product_analysis',props:{section:'margin-curve'}},
{id:'pricing-reports',label:'Relatórios de precificação',icon:'print',component:ProductAnalysisView,module:'fiscal',group:'pricing',routine:'fiscal.product_analysis',props:{section:'reports'}},
{id:'stock-inventory',label:'Inventário',icon:'boxes',component:ProductAnalysisView,module:'fiscal',group:'stock',routine:'fiscal.product_analysis',props:{section:'inventory'}},
{id:'stock-movements',label:'Movimentações',icon:'reconcile',component:ProductAnalysisView,module:'fiscal',group:'stock',routine:'fiscal.product_analysis',props:{section:'movements'}},
{id:'stock-curve',label:'Curva ABCD e giro',icon:'reports',component:ProductAnalysisView,module:'fiscal',group:'stock',routine:'fiscal.product_analysis',props:{section:'abcd'}},
{id:'stock-reports',label:'Relatórios de estoque',icon:'print',component:ProductAnalysisView,module:'fiscal',group:'stock',routine:'fiscal.product_analysis',props:{section:'stock-reports'}},
{id:'fiscal-reports',label:'Livros e relatórios fiscais',icon:'reports',component:ReportsView,module:'fiscal',routine:'fiscal.reports',props:{area:'fiscal'}},
{id:'periods',label:'Competências fiscais',icon:'periods',component:PeriodsView,module:'fiscal',routine:'fiscal.periods',props:{module:'fiscal'}},
{id:'accounting-sped',label:'SPED',icon:'book',component:SpedWorkspaceView,module:'accounting',routine:'accounting.journals',props:{area:'accounting'}},
{id:'journal',label:'Lançamentos contábeis',icon:'journal',component:JournalView,module:'accounting',routine:'accounting.journals',props:{initialSection:'journals'}},
{id:'fiscal-accounting',label:'Integração Fiscal',icon:'documents',component:FiscalSalesAccountingView,module:'accounting',routine:'accounting.journals'},
{id:'accounts',label:'Plano de contas',icon:'book',component:JournalView,module:'accounting',routine:'accounting.accounts',props:{initialSection:'accounts'}},
{id:'global-plans',label:'Gerenciar planos globais',icon:'book',component:GlobalPlansView,module:'accounting',routine:'accounting.accounts',admin:true},
{id:'histories',label:'Históricos e modelos',icon:'layers',component:MastersView,module:'accounting',routine:'accounting.histories',props:{area:'accounting'}},
{id:'centers',label:'Centros de custo',icon:'building',component:JournalView,module:'accounting',routine:'accounting.cost_centers',props:{initialSection:'cost-centers'}},
{id:'reports',label:'Livros e demonstrações',icon:'reports',component:ReportsView,module:'accounting',routine:'accounting.reports',props:{area:'accounting'}},
{id:'accounting-imports',label:'Importações contábeis',icon:'import',component:ModuleImportView,module:'accounting',routine:'accounting.imports',props:{area:'accounting'}},
{id:'title-imports',label:'Importação de títulos',icon:'import',component:ModuleImportView,module:'financial',routine:'financial.imports',props:{area:'financial'}},
{id:'auditor',label:'Auditorias, achados e relatórios',icon:'shield',component:AuditorView,module:'auditor',routine:'auditor.analyses'},
{id:'auditor-internal',label:'Auditoria da escrituração',icon:'book',component:AuditorView,module:'auditor',routine:'auditor.analyses',props:{initialSection:'internal'}},
{id:'auditor-standalone',label:'Auditoria avulsa',icon:'upload',component:AuditorView,module:'auditor',routine:'auditor.analyses',props:{initialSection:'standalone'}},
{id:'auditor-catalogs',label:'Catálogos e versões',icon:'book',component:AuditorView,module:'auditor',routine:'auditor.catalogs',props:{initialSection:'catalogs'}},
{id:'prosoft-fiscal',label:'Exportação Prosoft fiscal',icon:'import',component:ProsoftView,module:'fiscal',routine:'fiscal.prosoft',props:{area:'fiscal'}},
{id:'prosoft',label:'Integração Prosoft',icon:'import',component:ProsoftView,module:'accounting',routine:'accounting.prosoft'},
{id:'accounting-periods',label:'Competências contábeis',icon:'periods',component:PeriodsView,module:'accounting',routine:'accounting.periods',props:{module:'accounting'}},
{id:'finance',label:'Contas a pagar',icon:'finance',component:FinanceView,module:'financial',routine:'financial.titles',props:{initialKind:'payable'}},
{id:'receivables',label:'Contas a receber',icon:'finance',component:FinanceView,module:'financial',routine:'financial.titles',props:{initialKind:'receivable'}},
{id:'settlements',label:'Baixas e estornos',icon:'checks',component:FinanceView,module:'financial',routine:'financial.settlements',props:{initialKind:'payable',settlementsOnly:true}},
{id:'bank-imports',label:'Importação de extratos',icon:'import',component:ImportView,module:'financial',routine:'financial.reconciliation'},
{id:'reconcile',label:'Conciliação financeira',icon:'reconcile',component:ReconcileView,module:'financial',routine:'financial.reconciliation'},
{id:'financial-reports',label:'Consultas e relatórios financeiros',icon:'reports',component:ReportsView,module:'financial',routine:'financial.reports',props:{area:'financial'}},
{id:'financial-periods',label:'Competências financeiras',icon:'periods',component:PeriodsView,module:'financial',routine:'financial.periods',props:{module:'financial'}},
{id:'social-periods',label:'Competências sociais',icon:'periods',component:PeriodsView,module:'social',routine:'social.periods',props:{module:'social'}},
{id:'installation-identity',label:'Registro do sistema',icon:'settings',component:InstallationIdentityView,module:'system',admin:true,props:{openSection:navigate,openMfa:()=>{accountMfaOpen.value=true;}}},
{id:'assistant-settings',label:'Assistente · IA',icon:'assistant',component:AssistantSettingsView,module:'system',admin:true},
{id:'users',label:'Usuários e acessos',icon:'shield',component:UsersView,module:'system',admin:true},
{id:'postgres-manager',label:'Bases de dados',icon:'layers',component:PostgresManagerView,module:'tools',tool:'postgres'},
{id:'sqlite-manager',label:'Banco SQLite',icon:'layers',component:SqliteManagerView,module:'tools',tool:'sqlite',admin:true},
{id:'minio-manager',label:'MinIO',icon:'folder',component:MinioAdministrationView,module:'tools',tool:'minio'},
{id:'local-storage-manager',label:'Armazenamento local',icon:'folder',component:LocalStorageManagerView,module:'tools',tool:'local-files',admin:true},
{id:'certificates',label:'Certificados digitais',icon:'shield',component:CertificatesView,module:'tools',admin:true},
{id:'downloads',label:'Downloads',icon:'download',component:DownloadsView,module:'tools'},
{id:'backups',label:'Backups remotos',icon:'folder',component:BackupsView,module:'system',admin:true},
{id:'docker-updates',label:'Atualização da aplicação',icon:'refresh',component:DockerUpdatesView,module:'system',admin:true},
{id:'groups',label:'Grupos de usuários',icon:'layers',component:GroupsView,module:'system',admin:true},
{id:'storage',label:'Arquivos e backup',icon:'folder',component:StorageView,module:'system',routine:'system.storage'},
{id:'audit',label:'Auditoria',icon:'shield',component:SettingsView,module:'system',routine:'system.audit',props:{initialSection:'audit'}}];
const permittedMenus=computed(()=>menus
  .filter(m=>(!m.admin||state.session?.user?.role==='admin')&&(!m.routine||can(m.routine))&&(!m.tool||state.session?.tools?.includes(m.tool)))
  .map(m=>m.tool==='postgres'&&state.session?.vendor_tools?.postgres?{...m,label:'pgAdmin 4',newTab:state.session.vendor_tools.postgres}:m));
const navGroups=computed(()=>Object.entries({registrations:'Cadastros',fiscal:moduleNames.fiscal,pricing:'Precificação',stock:'Estoque',...moduleNames,federal:'Federal',integrations:'Integrações',tools:'Ferramentas'}).map(([id,name])=>({id,name,items:permittedMenus.value.filter(m=>(m.group||m.module)===id)})).filter(g=>g.items.length));

const workspaceKey=ref(0);let navigationId=0;
const certificateAlerts = ref(0);
let certificateWatch = 0, certificateTimer, certificateRefreshRunning = false;
let priorCertificates = new Map();
async function checkCertificates() {
  const token = certificateWatch;
  if (certificateRefreshRunning) return;
  certificateRefreshRunning = true;
  try {
    const {items} = await api('/certificates');
    if (token !== certificateWatch) return;
    const alerts = items.filter(needsCertificateAttention);
    certificateAlerts.value = alerts.length;
    const urgency = row => row.status === 'expiring'
      ? (row.days_left <= 7 ? 'week' : row.days_left <= 15 ? 'fortnight' : 'month') : row.status;
    const changedAlerts = alerts.filter(row => priorCertificates.get(row.id)?.urgency !== urgency(row));
    const replacements = items.filter(row => row.replaced_at && priorCertificates.has(row.id) &&
      priorCertificates.get(row.id)?.fingerprint !== row.certificate?.fingerprint);
    if (changedAlerts.length) {
      notify(changedAlerts.length+' certificado(s) A1 requer(em) atenção em Ferramentas → Certificados digitais.','warning');
    }
    if (replacements.length) {
      notify(replacements.length+' certificado(s) A1 substituído(s). Confira o registro em Certificados digitais.','info');
    }
    priorCertificates = new Map(items.map(row => [row.id,{urgency:urgency(row),fingerprint:row.certificate?.fingerprint}]));
  } catch { /* The inventory view offers its own retry. */ }
  finally { if (token===certificateWatch) certificateRefreshRunning=false; }
}
const certificateAdministrator = computed(() => state.session?.authenticated &&
  state.session.user?.role==='admin' && !state.session.demo ? state.session.user.id : null);
watch(certificateAdministrator, uid => {
  clearInterval(certificateTimer);
  certificateWatch++;
  certificateAlerts.value = 0;
  certificateRefreshRunning = false;
  priorCertificates.clear();
  if (uid) {
    checkCertificates();
    certificateTimer = setInterval(checkCertificates,300000);
  }
});
watch(() => state.certificateRefresh, () => { if (certificateAdministrator.value) checkCertificates(); });
onUnmounted(() => { clearInterval(certificateTimer); certificateWatch++; });
const openTabs=ref([OVERVIEW_TAB_ID]),mobileMenu=ref(false),search=ref(''),searchOpen=ref(false),confirmInput=ref('');
const groupIcons = {registrations:'building', fiscal:'receipt', accounting:'journal', financial:'finance',
  pricing:'tag', stock:'boxes', federal:'filecheck', social:'user', auditor:'checks', system:'gear', integrations:'link', tools:'layers'};
const compactNav = ref(false), desktopNav = ref(false), railGroup = ref(''), railTop = ref(0);
const isRail = computed(() => desktopNav.value && compactNav.value);
const sidebar = ref(null);
let desktopMedia;
function navPreference() { return 'escriture.sidebar.' + state.session?.user?.id; }
watch(() => state.session?.user?.id, () => {
  railGroup.value = '';
  try { compactNav.value = localStorage.getItem(navPreference()) === 'compact'; }
  catch { compactNav.value = false; }
}, {immediate:true});
function toggleSidebar() {
  compactNav.value = !compactNav.value;
  railGroup.value = '';
  try { localStorage.setItem(navPreference(), compactNav.value ? 'compact' : 'expanded'); } catch {}
}
function syncNavSize() {
  desktopNav.value = desktopMedia.matches;
  railGroup.value = '';
  if (desktopNav.value) mobileMenu.value = false;
}
function dismissRail(restore = false) {
  if (!railGroup.value) return;
  const summary = sidebar.value?.querySelector('[data-group="' + railGroup.value + '"]');
  railGroup.value = '';
  if (restore) nextTick(() => summary?.focus());
}
function selectGroup(event, id) {
  if (!isRail.value) return;
  event.preventDefault();
  railTop.value = Math.max(8, Math.min(event.currentTarget.getBoundingClientRect().top, window.innerHeight - 250));
  railGroup.value = railGroup.value === id ? '' : id;
}
function outsideSidebar(event) {
  if (!sidebar.value?.contains(event.target)) dismissRail();
}
onMounted(() => {
  desktopMedia = matchMedia('(min-width: 761px)');
  syncNavSize();
  desktopMedia.addEventListener('change', syncNavSize);
  document.addEventListener('pointerdown', outsideSidebar);
  document.addEventListener('focusin', outsideSidebar);
});
onUnmounted(() => {
  desktopMedia?.removeEventListener('change', syncNavSize);
  document.removeEventListener('pointerdown', outsideSidebar);
  document.removeEventListener('focusin', outsideSidebar);
});
const visibleTabs=computed(()=>openTabs.value.map(id=>menus.find(m=>m.id===id)).filter(Boolean));
const current=computed(()=>permittedMenus.value.find(x=>x.id===state.tab)||menus[0]);
const viewsWithMenuTitle = new Set([MastersView, SettingsView, ReportsView, ModuleImportView, ProductAnalysisView]);
const currentProps = computed(() => {
  const {component, label, props} = current.value;
  return viewsWithMenuTitle.has(component) ? {...props, pageTitle: label} : props;
});
watch(permittedMenus,items=>{const ids=new Set(items.map(m=>m.id));openTabs.value=openTabs.value.filter(id=>ids.has(id));if(!ids.has(state.tab))state.tab='dashboard';});const filteredMenu=computed(()=>permittedMenus.value.filter(x=>normalized(x.label).includes(normalized(search.value))));const filteredCompanies=computed(()=>state.companies.filter(x=>normalized(`${x.code} ${x.name} ${x.tax_id}`).includes(normalized(search.value))));
const login=ref({username:'',password:''}),loginError=ref(''),loginBusy=ref(false);
const loginChallenge=ref(''),loginCode=ref(''),accountMfaOpen=ref(false);
watch(()=>state.tab,id=>{if(!openTabs.value.includes(id))openTabs.value.push(id);mobileMenu.value=false;});watch(()=>state.confirm,()=>{confirmInput.value='';});
let awaitingFirstCompany = false;
function openAssistedAtStartup() {
  awaitingFirstCompany = !state.companyId;
  if (awaitingFirstCompany || state.module !== 'fiscal' || !permittedMenus.value.some(menu => menu.id === 'assisted')) return;
  if (!openTabs.value.includes('assisted')) openTabs.value.push('assisted');
  prepareAssistedOverview();
}
async function initialize(){const initialNavigation=navigationId;try{
  await refreshSession();
  if(!state.session?.authenticated || initialNavigation!==navigationId || state.editor)return;
  let saved;
  try {
    saved=JSON.parse(window.sessionStorage.getItem('escritura.console-return') || 'null');
    window.sessionStorage.removeItem('escritura.console-return');
  } catch {}
  if(saved?.user===state.session.user.id && Array.isArray(saved.tabs)) {
    const permitted=new Set(permittedMenus.value.map(m=>m.id));
    openTabs.value=saved.tabs.filter(id=>permitted.has(id));
    if(permitted.has(saved.active)) { state.tab=saved.active;return; }
  }
  if(!state.companyId)state.tab='companies';
  openAssistedAtStartup();
}catch(e){loginError.value=e.message;state.loading=false;}}
watch(()=>state.contextBusy, busy=>{
  if (!busy && awaitingFirstCompany && state.companyId) openAssistedAtStartup();
});
onMounted(()=>{void loadIdentity().catch(()=>{});void initialize();});
async function navigate(id){if(state.confirm||state.contextBusy)return;if(state.editor){notify('Feche a janela em edição para navegar para outra guia.','warning');return;}const target=permittedMenus.value.find(m=>m.id===id);if(!target)return;
 if(target.newTab){
   window.open(target.newTab,'_blank','noopener');
   searchOpen.value=false;
   mobileMenu.value=false;
   return;
 }
 const consolePath=state.session?.vendor_tools?.[target.tool];
 if(consolePath){
   try { window.sessionStorage.setItem('escritura.console-return',JSON.stringify({user:state.session.user.id,tabs:openTabs.value,active:state.tab})); } catch {}
   window.location.assign(consolePath);
   return;
 }
 const request=++navigationId;try{if(target.module&&!['system','registrations','tools','integrations'].includes(target.module)&&target.module!==state.module&&state.companyId){const activated=await activate(state.companyId,undefined,target.module);if(activated===false)return;}if(request!==navigationId)return;state.tab=id;searchOpen.value=false;}catch(e){notify(e.message,'error');}}
state.navigate=navigate;
async function closeTab(id){if(state.editor||state.confirm||state.contextBusy)return;const remaining=removeWorkspaceTab(openTabs.value,id);if(remaining===openTabs.value)return;const ix=openTabs.value.indexOf(id);if(state.tab===id){await navigate(remaining[Math.max(0,ix-1)]);if(state.tab===id)return;}openTabs.value=removeWorkspaceTab(openTabs.value,id);}
async function closeOtherTabs(){
 if(openTabs.value.length<2||state.confirm)return;
 const confirmed=await ask({title:'Fechar as outras guias?',message:'Todas as outras guias serão fechadas e a Visão geral permanecerá aberta. Alterações e preenchimentos ainda não salvos nessas guias serão descartados. Os dados já salvos não serão alterados.',confirmLabel:'Fechar outras guias',danger:true});
 if(!confirmed)return;
 // Invalidate pending navigation before discarding cached views after explicit consent.
 navigationId++;state.editor=null;state.tab=OVERVIEW_TAB_ID;openTabs.value=[OVERVIEW_TAB_ID];workspaceKey.value++;
}
async function contextChange(id,p=undefined){try{await activate(Number(id),p);}catch(e){notify(e.message,'error');}}
function cancelLoginMfa(){loginChallenge.value='';loginCode.value='';loginError.value='';}
async function signIn(demo=false){
  if(loginBusy.value)return;
  loginBusy.value=true;loginError.value='';
  try{
    const result=loginChallenge.value
      ?await api('/login/mfa',{method:'POST',body:{challenge:loginChallenge.value,code:loginCode.value}})
      :await api(demo?'/demo-login':state.session?.setup_required?'/setup':'/login',{method:'POST',body:demo?{}:login.value});
    if(result?.mfa_required){loginChallenge.value=result.challenge;return;}
    cancelLoginMfa();await initialize();
  }catch(e){if(['mfa_expired','mfa_rate_limited'].includes(e.code))cancelLoginMfa();loginError.value=e.message;}
  finally{loginBusy.value=false;login.value.password='';loginCode.value='';}
}
async function signOut(){if(state.editor)return;accountMfaOpen.value=false;await api('/logout',{method:'POST',body:{}});state.companyId=null;state.companies=[];await initialize();}
async function chooseSearchCompany(c){searchOpen.value=false;await contextChange(c.id);}
function confirmAction(){if(state.confirm.required&&!confirmInput.value.trim())return;answer(state.confirm.inputLabel?confirmInput.value.trim():true);}
</script>
<template><div v-if="state.loading" class="boot-screen"><img :src="identity.icon||'/brand.svg'" alt=""/><h1>{{identity.display_name}}</h1><p><Icon name="loading"/>Preparando seu espaço de trabalho...</p></div>
<div v-else-if="!state.session?.authenticated" class="login-page"><section class="login-intro"><div class="brand"><InstallationBrand dark/></div><span class="eyebrow">ESCRITÓRIO CONECTADO</span><h1>Uma empresa.<br>Todo o contexto.</h1><p>Documentos, escrituração e financeiro no mesmo espaço de trabalho. Cada registro com origem, conferência e rastreabilidade.</p><div class="login-points"><span><Icon name="building"/>Empresa sempre identificada</span><span><Icon name="layers"/>Fiscal, contábil e financeiro</span><span><Icon name="shield"/>Histórico e competências protegidos</span></div><small>{{identity.display_name}} · {{applicationVersion}}</small></section><section class="login-card"><h2>{{state.session?.setup_required?'Prepare seu escritório':'Acesse seu escritório'}}</h2><p>{{state.session?.setup_required?'Crie o responsável pelo ambiente. Seus dados serão armazenados nesta instalação.':'Informe suas credenciais para continuar.'}}</p><div v-if="loginError" class="message error" role="alert">{{loginError}}</div><form v-if="loginChallenge" @submit.prevent="signIn(false)"><label>Código do autenticador ou de recuperação<input v-model="loginCode" autocomplete="one-time-code" required maxlength="64"/></label><button class="button primary full" :disabled="loginBusy">Verificar e entrar</button><button type="button" class="button outline full" :disabled="loginBusy" @click="cancelLoginMfa">Voltar</button></form><form v-else @submit.prevent="signIn(false)"><label>Usuário<input v-model="login.username" autocomplete="username" required autofocus placeholder="Seu usuário"/></label><label>Senha<input v-model="login.password" type="password" :autocomplete="state.session?.setup_required?'new-password':'current-password'" required :minlength="state.session?.setup_required?12:1" placeholder="Sua senha"/><small v-if="state.session?.setup_required">Use pelo menos 12 caracteres.</small></label><button class="button primary full" :disabled="loginBusy"><Icon v-if="loginBusy" name="loading"/>{{state.session?.setup_required?'Criar acesso e continuar':'Entrar'}}<Icon name="arrow"/></button></form><div v-if="state.session?.demo&&!loginChallenge" class="demo-login"><span>Conheça os fluxos com dados fictícios</span><button class="button outline full" @click="signIn(true)" :disabled="loginBusy">Entrar na demonstração<Icon name="arrow"/></button></div><PwaInstall/></section></div>
<div v-else class="app-shell">
<aside ref="sidebar" id="workspace-navigation" class="sidebar" :class="{visible:mobileMenu,'sidebar-compact':isRail}"
  @keydown.esc="dismissRail(true)">
  <div class="brand">
    <img v-if="isRail" class="rail-brand" :src="identity.icon || '/brand.svg'" :alt="identity.display_name">
    <InstallationBrand v-else/>
    <button class="icon-button mobile-only" @click="mobileMenu=false" aria-label="Fechar navegação"><Icon name="close"/></button>
    <button class="sidebar-toggle" type="button" aria-controls="workspace-navigation" :aria-expanded="!isRail"
      :aria-label="isRail ? 'Expandir menu lateral' : 'Recolher menu lateral'"
      :title="isRail ? 'Expandir menu lateral' : 'Recolher menu lateral'" @click="toggleSidebar">
      <Icon :name="isRail ? 'right' : 'left'" :size="16"/>
    </button>
  </div>
  <div v-if="!isRail" class="nav-label">ESPAÇO DE TRABALHO</div>
  <nav aria-label="Navegação principal" tabindex="0">
    <button :class="{selected:state.tab==='dashboard'}" :aria-current="state.tab==='dashboard' ? 'page' : undefined"
      data-view="dashboard" aria-label="Visão geral" title="Visão geral" @click="dismissRail(true);mobileMenu=false;navigate('dashboard')"><Icon name="dashboard"/><span v-if="!isRail">Visão geral</span></button>
    <details v-for="group in navGroups" :key="group.id + (isRail ? '-rail' : '')"
      :open="isRail ? railGroup===group.id : group.id===(current.group||current.module)||(!current.group&&group.id===state.module)">
      <summary :data-group="group.id" :title="group.name" :aria-label="group.name"
        :class="{'rail-current':group.id===(current.group||current.module)}" @click="selectGroup($event,group.id)">
        <Icon v-if="isRail || ['pricing','stock'].includes(group.id)" :name="groupIcons[group.id]" :size="isRail ? 18 : 15"/><span v-if="!isRail">{{group.name}}</span>
      </summary>
      <div class="nav-items" :style="isRail ? {top:railTop+'px','--rail-top':railTop+'px'} : undefined">
        <strong v-if="isRail" class="rail-heading">{{group.name}}</strong>
        <template v-for="m in group.items" :key="m.id">
          <a v-if="m.newTab" class="console-link" :href="m.newTab" target="_blank" rel="noopener"
            :aria-label="m.label + ' (abre em nova guia)'" @click="mobileMenu=false;dismissRail(true)">
            <Icon :name="m.icon"/><span>{{m.label}}</span><Icon class="console-link-icon" name="external" :size="13"/>
          </a>
          <button v-else :data-view="m.id" :class="{selected:state.tab===m.id}" :aria-current="state.tab===m.id ? 'page' : undefined" @click="dismissRail(true);mobileMenu=false;navigate(m.id)">
            <Icon :name="m.icon"/><span>{{m.label}}</span>
            <small v-if="m.id==='certificates' && certificateAlerts" class="certificate-alert-count" :aria-label="certificateAlerts+' alertas'">{{certificateAlerts}}</small>
          </button>
        </template>
      </div>
    </details>
  </nav>
  <div class="sidebar-bottom">
    <PwaInstall :compact="isRail"/>
    <div class="office-sign" :title="identity.footer_name||identity.display_name"><span class="office-monogram">
      <img v-if="identity.icon" :src="identity.icon" alt=""/><template v-else>{{Array.from(identity.footer_name||identity.display_name)[0]?.toLocaleUpperCase()}}</template>
    </span><div v-if="!isRail"><strong>{{identity.footer_name||identity.display_name}}</strong><small v-if="identity.footer_line">{{identity.footer_line}}</small></div></div>
    <div class="connection" :title="'Conectado · '+applicationVersion"><span class="dot green"></span><span :class="{'sr-only':isRail}">Conectado</span><small v-if="!isRail">{{applicationVersion}}</small></div>
  </div>
</aside><div v-if="mobileMenu" class="sidebar-scrim" @click="mobileMenu=false"></div>
<AssistantCorePanel v-if="assistantOpen && assistantAvailable" @close="assistantOpen=false"/>
<BaseModal v-else-if="assistantOpen" title="Assistente integrado" narrow @close="assistantOpen=false">
  <div class="assistant-welcome"><span class="assistant-avatar"><Icon name="assistant" :size="28"/></span><div><h3>Como podemos começar?</h3><p v-if="!state.companyId">Selecione uma empresa e confira a competência para conversar com o assistente. O atendimento fica vinculado ao seu usuário e ao contexto escolhido.</p><p v-else>O assistente desta versão tem operações nos módulos Fiscal, Contábil e Financeiro. Abra um desses módulos pelo menu para continuar.</p></div></div>
  <template #footer><button class="button" @click="assistantOpen=false">Fechar</button><button v-if="!state.companyId" class="button primary" @click="chooseAssistantContext">Selecionar empresa e competência</button></template>
</BaseModal>
<AssistantLauncher :key="state.session.user.id" :user="state.session.user.id" :disabled="assistantLocked" :expanded="assistantOpen" @toggle="assistantOpen=!assistantOpen"/>
<AccountMfa v-if="accountMfaOpen" @close="accountMfaOpen=false"/><div class="workspace"><header class="topbar"><button class="icon-button mobile-only" @click="mobileMenu=true" aria-label="Abrir navegação"><Icon name="menu"/></button><WorkspaceContext ref="workspaceContext"/><button class="global-search" @click="search='';searchOpen=true" aria-label="Buscar módulo ou empresa"><Icon name="search"/><span>Buscar no escritório</span><kbd>⌕</kbd></button><div class="user-menu"><span class="user-avatar">{{(state.session.user?.username||state.session.user?.name||'C').slice(0,1).toUpperCase()}}</span><span>{{state.session.user?.username||state.session.user?.name||'Operador'}}</span><button v-if="!state.session.demo" class="icon-button" @click="accountMfaOpen=true" aria-label="Verificação em duas etapas" title="Verificação em duas etapas"><Icon name="shield" :size="17"/></button><button class="icon-button" @click="signOut" aria-label="Sair da aplicação" title="Sair"><Icon name="logout" :size="17"/></button></div></header>
<div v-if="state.session.demo" class="demo-banner"><Icon name="info" :size="14"/><span>Ambiente de demonstração · dados fictícios</span><span>Faça os testes sem usar documentos reais.</span></div>
<WorkspaceTabs :tabs="visibleTabs" :active-id="state.tab" :locked="!!state.editor||!!state.confirm||state.contextBusy" @navigate="navigate" @close="closeTab" @close-others="closeOtherTabs"><div v-if="state.companyId" class="context-locks"><span>{{current.group==='pricing'?'Precificação':current.group==='stock'?'Estoque':moduleNames[state.module]}} · {{state.period.slice(0,4)}}</span><span>{{state.contextPreferences.month?`Competência sugerida: ${state.contextPreferences.month}/${state.period.slice(0,4)}`:'Competência livre'}}{{state.contextPreferences.year?' · Ano fixado':''}}</span></div></WorkspaceTabs>
<main id="workspace-panel" class="main-content" role="tabpanel" :aria-labelledby="`workspace-tab-${state.tab}`" tabindex="0"><EmptyState v-if="!state.companyId&&!current.tool&&!['companies','installation-identity','users','groups','docker-updates','backups','accounting-offices','downloads','certificates','nfstock'].includes(state.tab)" title="Escolha a empresa de trabalho" :text="['dfe','nfse-national'].includes(state.tab) ? 'Use F8 para selecionar uma empresa autorizada e conferir o exercício.' : 'Ative uma empresa para acessar seus documentos, lançamentos e relatórios.'" icon="building"><button class="button primary" @click="navigate('companies')">Abrir empresas<Icon name="arrow"/></button></EmptyState><KeepAlive v-else :key="workspaceKey"><component :is="current.component" :key="state.tab" v-bind="currentProps || {}"/></KeepAlive></main></div></div>
<BaseModal v-if="state.confirm" :title="state.confirm.title" narrow @close="answer(false)"><p class="confirm-message">{{state.confirm.message}}</p><label v-if="state.confirm.inputLabel">{{state.confirm.inputLabel}}<textarea v-model="confirmInput" rows="3" :required="state.confirm.required" autofocus/></label><template #footer><button class="button" @click="answer(false)">Voltar</button><button class="button" :class="state.confirm.danger?'danger':'primary'" :disabled="state.confirm.required&&!confirmInput.trim()" @click="confirmAction">{{state.confirm.confirmLabel}}</button></template></BaseModal>
<BaseModal v-if="searchOpen" title="Buscar no escritório" narrow @close="searchOpen=false"><div class="search-field"><Icon name="search"/><input v-model="search" placeholder="Módulo, empresa ou CNPJ" autofocus/></div><div class="search-results"><small>MÓDULOS</small><template v-for="m in filteredMenu" :key="m.id"><a v-if="m.newTab" class="console-link" :href="m.newTab" target="_blank" rel="noopener" :aria-label="m.label + ' (abre em nova guia)'" @click="searchOpen=false"><Icon :name="m.icon"/><span>{{m.label}}</span><Icon name="external" :size="15"/></a><button v-else @click="navigate(m.id)"><Icon :name="m.icon"/><span>{{m.label}}</span><Icon name="arrow" :size="15"/></button></template><small v-if="filteredCompanies.length">EMPRESAS</small><button v-for="c in filteredCompanies.slice(0,6)" :key="c.id" @click="chooseSearchCompany(c)"><Icon name="building"/><span>{{c.code}} · {{c.trade_name||c.name}}</span><span v-if="c.id===state.companyId" class="badge success">Ativa</span></button></div></BaseModal>
<div class="toast-stack" aria-live="polite"><div v-for="t in state.toasts" :key="t.id" class="toast" :class="t.type" role="status"><Icon :name="t.type==='success'?'check':'alert'"/><span>{{t.message}}</span><button class="icon-button" @click="state.toasts=state.toasts.filter(x=>x.id!==t.id)" aria-label="Fechar aviso"><Icon name="close" :size="14"/></button></div></div>
</template>

<style scoped>
.assistant-launcher{position:fixed;right:20px;bottom:20px;z-index:30;gap:9px;border-radius:24px;background:#f2f4f6;border-color:#cbd5df;color:#284756;min-height:46px;padding:7px 17px 7px 8px;box-shadow:0 3px 12px #20384824}
.assistant-avatar{display:inline-flex;align-items:center;justify-content:center;width:32px;height:32px;flex:none;border-radius:50%;background:#e1e8ed;color:#35586a}
.assistant-welcome{display:flex;align-items:flex-start;gap:14px}
.assistant-welcome .assistant-avatar{width:44px;height:44px}
.assistant-welcome p{margin-top:10px;font-size:13px;line-height:1.6;color:var(--muted)}
.main-content{padding-bottom:88px}
@media(max-width:760px){.assistant-launcher{right:12px;bottom:calc(12px + env(safe-area-inset-bottom));min-height:44px}.main-content{padding-bottom:calc(84px + env(safe-area-inset-bottom))}}
@media print{.assistant-launcher{display:none}.main-content{padding-bottom:0}}
.certificate-alert-count{margin-left:auto;color:#774d0c;background:#fff0ca;border-radius:8px;padding:1px 5px;font-weight:700}
</style>
