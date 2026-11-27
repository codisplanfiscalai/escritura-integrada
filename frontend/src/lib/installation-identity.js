import { reactive } from 'vue';
import { api } from './workspace.js';

export const identity = reactive({
  display_name:'Escriture',short_name:'Escriture',footer_name:'',footer_line:'',
  primary:'#245AD4',secondary:'#0B1B29',font:'system',revision:0,
  logo:null,logo_dark:null,icon:null,font_available:false
});

export function applyIdentity(next) {
  Object.assign(identity,next);
  document.title=identity.display_name;
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content',identity.secondary);
  document.querySelector('meta[name="apple-mobile-web-app-title"]')?.setAttribute('content',identity.short_name);
  const favicon=document.querySelector('link[rel="icon"]');
  favicon?.setAttribute('href',identity.icon ? '/identity/icon-32.png?v='+identity.revision : '/brand.svg');
  favicon?.setAttribute('type',identity.icon?'image/png':'image/svg+xml');
  document.querySelector('link[rel="apple-touch-icon"]')?.setAttribute('href',identity.icon ? '/identity/icon-180.png?v='+identity.revision : '/icons/escriture-apple-180.png');
  document.querySelector('link[rel="manifest"]')?.setAttribute('href','/manifest.webmanifest?v='+identity.revision);
  const existingTheme=document.getElementById('installation-theme');
  const theme=existingTheme || document.createElement('link');
  theme.id='installation-theme';
  theme.rel='stylesheet';
  theme.href='/identity/theme.css?v='+identity.revision;
  if (!existingTheme) document.head.append(theme);
}
export async function loadIdentity(){
  const next=await api('/installation-identity');
  applyIdentity(next);
  return next;
}
