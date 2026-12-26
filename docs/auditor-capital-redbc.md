# Auditor: redução de base de IBS/CBS em bens de capital

Referência técnica: [NT 2025.002-RTC v1.62, 23/12/2026](https://www.nfe.fazenda.gov.br/portal/exibirArquivo.aspx?AspxAutoDetectCookieSupport=1&conteudo=jSbrC2dPO8M%3D), campos UB16a a UB16c e validações UB35-10, UB54-10, UB54a-10 e UB67-10. Os campos `vRedBCIBS` e `vRedBCCBS` representam valores monetários separados; não são percentuais. A fórmula usa a base declarada menos a redução específica, sem pressupor que o benefício é legalmente cabível. A omissão de uma redução equivale a zero apenas na operação aritmética, não no dado original.

O Auditor distingue o indicador 1 (bem móvel usado), 2 (venda de bem de capital) e 3 (revenda de bem de capital), preserva os campos e os DF-e referenciados por item. Para NF-e 55 com grupo e dados simples completos, calcula separadamente IBS UF, IBS Município, soma IBS e CBS, em Decimal com arredondamento comercial por componente; compara os valores inclusive zero explícito e tolerância de R$ 0,01. Reduções negativas, maiores que a base, duplicadas, ausentes simultaneamente, indicador incompatível, outro modelo e grupos adicionais não são recalculados. `gRed`, diferimento, devolução, créditos presumidos e demais grupos especiais permanecem sujeitos a revisão própria.

- A memória específica aparece no inspetor, PDF de auditoria e planilha visível Redução de base IBS CBS. O comparativo regular não agrega esses recálculos parciais.
- A recepção assistida não aplica regra nominal a item com indicador de bem de capital mesmo quando o grupo estiver ausente. Resultados históricos de recepção/auditoria permanecem preservados; não há reclassificação em massa.
- Nenhum valor determina direito a benefício, crédito, débito exigível, emissão, escrituração, classificação ou saldo. Conferir aquisição, documento original, vigência, operação e enquadramento legal. Janeiro/fevereiro de 2027 permanecem em teste conforme comunicado conjunto de 23/12/2026.

Caso sintético (não é uma nota homologada): base declarada R$ 110.000,00, CBS com redução R$ 90.000,00 e IBS sem redução indicada. Base CBS R$ 20.000,00; IBS R$ 110.000,00; CBS aritmética R$ 2.080,00 à alíquota informada de 10,40%. A aplicação não replica a redução da CBS no IBS. Referência do XML é evidência declarada, não prova de aquisição.

Validação: testes unitários e HTTP, relatório XLSX/PDF, PostgreSQL 17.12 real descartável, interface Chromium pelo F8 e inspeção do documento. Nenhuma consulta externa autenticada ou homologação fiscal.
