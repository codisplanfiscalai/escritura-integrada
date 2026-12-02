<script setup>
const sections = [
  { title:'Guias de recolhimento', services:[
    ['DAS do Simples Nacional','Emita o documento de arrecadação correspondente à apuração da empresa.','https://www.gov.br/pt-br/servicos/emitir-das-para-pagamento-de-tributos-do-simples-nacional'],
    ['DARF pelo Sicalc','Calcule e emita o DARF para os códigos de receita atendidos pelo Sicalc.','https://www.gov.br/receitafederal/pt-br/assuntos/orientacao-tributaria/pagamentos-e-parcelamentos/darf-calculo-e-impressao-programa-sicalc-1'],
    ['DARF da DCTFWeb','Consulte a declaração e a guia vinculada aos débitos declarados.','https://www.gov.br/pt-br/servicos/declarar-debitos-e-creditos-tributarios-federais'],
    ['Guia do FGTS Digital','Consulte os débitos do empregador e emita a guia no FGTS Digital.','https://www.gov.br/pt-br/servicos/emissao-de-guia-para-recolhimento-do-fgts-atraves-do-fgts-digital']]},
  { title:'Certidões e regularidade', services:[
    ['Regularidade fiscal federal · RFB/PGFN','Consulte a situação perante a Receita e a Dívida Ativa da União. O resultado depende da situação do contribuinte.','https://www.gov.br/pt-br/servicos/emitir-certidao-de-regularidade-fiscal'],
    ['Regularidade do FGTS · CRF','Consulte o certificado de regularidade do empregador na Caixa.','https://consulta-crf.caixa.gov.br/consultacrf/pages/consultaEmpregador.jsf'],
    ['Débitos trabalhistas · CNDT','Consulte a certidão perante a Justiça do Trabalho.','https://cndt-certidao.tst.jus.br/']]}
];
</script>

<template>
 <section class="view federal-view">
  <header><h1>Guias e certidões</h1><p>Escolha o serviço. Ele abre em outra aba para você conferir o contribuinte e concluir o atendimento no órgão responsável.</p></header>
  <section v-for="section in sections" :key="section.title"><h2>{{section.title}}</h2>
   <ul><li v-for="[title,description,url] in section.services" :key="url"><div><strong>{{title}}</strong><p>{{description}}</p></div>
    <a class="button outline" :href="url" target="_blank" rel="noopener noreferrer" :aria-label="'Abrir serviço oficial: '+title">Abrir serviço oficial</a></li></ul>
  </section>
 </section>
</template>
<style scoped>
.federal-view{max-width:70rem}.federal-view h2{font-size:1.1rem;margin:1.6rem 0 .5rem}.federal-view ul{margin:0;padding:0;list-style:none}.federal-view li{display:flex;align-items:center;justify-content:space-between;gap:1rem;padding:.85rem 0;border-bottom:1px solid var(--border,#d7dce0)}.federal-view p{margin:.35rem 0;color:var(--muted,#536170)}.federal-view a{white-space:nowrap;text-decoration:none}@media(max-width:600px){.federal-view li{align-items:flex-start;flex-direction:column}}
</style>
