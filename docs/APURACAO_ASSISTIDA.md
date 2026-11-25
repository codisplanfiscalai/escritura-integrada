# Preparação assistida da apuração

A rotina continua sendo uma memória revisada pelo escritório, não um motor de enquadramento tributário, guia ou transmissão. Preparar, conferir cálculo, salvar memória e finalizar são ações separadas.

- Documentos escriturados da competência são reunidos em um rascunho, com 50 bases por página e até 1.000 bases. Cancelamentos conforme livro não compõem bases.
- Não se presume que total da nota seja base, nem que entrada gere crédito. Natureza e fundamento começam vazios. A sugestão de base só aceita declarações inequívocas conhecidas de ICMS/ISS; valores ausentes, conflitantes ou outros tributos permanecem vazios para revisão.
- Uma regra é sugerida apenas quando exatamente uma atende tributo, vigência, situação, direção, CFOP/NCM e empresa. Campos comuns são aplicados expressamente às bases selecionadas. O servidor revalida todas as escolhas.
- A competência fixada é uma sugestão editável; a edição manual permanece. O rascunho fica vinculado à empresa/ano/módulo de abertura.
- Só ajustes e saldo anterior retira bases apenas do rascunho após confirmação. A ausência de bases ainda exige marcar a declaração correspondente; nenhum documento é excluído.
- A prévia usa o mesmo cálculo Decimal do salvamento e não escreve operações, auditoria, memórias ou finalizações. Informa documentos omitidos, itens parciais e pendentes para revisão, sem declarar cobertura fiscal automaticamente.
- Respostas antigas e cliques repetidos são descartados. Editar o rascunho invalida a prévia. Alterações em bases/regras/ajustes/saldo impedem salvar a prévia antiga. O inventário de IDs, versões e situações protege também contra novos documentos ou documentos omitidos alterados.
- Memórias novas com inventário registrado ficam desatualizadas quando ele muda; finalização e transporte continuam sujeitos aos controles existentes. Chamadas legadas sem fingerprints continuam aceitas. Não houve alteração de arredondamento, centavos, fechamento, idempotência ou compensação entre tributos.

Testes de API e de componentes usam dados sintéticos. A validação local de build e testes não substitui a aceitação visual do navegador ou homologação de cenários fiscais reais.

## Serviços e expansão

O leitor nacional preserva base ISS e, quando presentes, bases PIS/Cofins declaradas. A preparação assistida as sugere sem usar valor contábil, retenção ou imposto como base. O perfil de escrituração não constitui uma regra de crédito e não modifica os fatos declarados. A integração completa CBS/IBS, os modelos recuperados e os geradores SPED estão discriminados em [ESCRITURACAO_RECEPCAO_SPED_APURACAO.md](ESCRITURACAO_RECEPCAO_SPED_APURACAO.md).

Para o painel documental e as consultas oficiais, consulte o [guia da integração de apuração assistida](APURACAO_ASSISTIDA_INTEGRACAO.md).
