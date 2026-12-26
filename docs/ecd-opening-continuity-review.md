# ECD: conferência opcional de continuidade da abertura

Contábil > SPED > ECD > **Incluir conferência de abertura**. O download
preparatório JSON usa `include_opening_trace=true` no GET de
`/api/companies/{cid}/sped-generator/accounting-snapshot`. A opção não altera
escrituração, saldos, parâmetros, vínculo de contas ou a competência. Sem a
opção, o contrato anterior continua inalterado. Permissões de leitura e
exportação contábil, empresa e exercício ativos são revalidados pelo endpoint.

O novo bloco `opening_continuity_trace` diferencia:

- abertura nativa com auditoria explícita e importação de aberturas confirmada
  (`openings-v1/v2`), com lote, arquivo, fingerprint e seleção;
- referências duplicadas ao mesmo lançamento não geram novas partidas;
- histórico anterior ao recorte, abertura, estorno diretamente vinculado e
  demais movimentos do dia, por conta e centro de custo, sem inventar a ordem
  intradiária;
- saldo observado antes e depois do dia; a ausência de partidas anteriores é
  nula, diferente de um saldo observado zero. A sobreposição de abertura com
  saldo anterior não comprova duplicidade: é indicação de conferência;
- estorno posterior ao fim do recorte não entra na aritmética; a referência
  permanece identificada como alvo não presente no snapshot.

Exemplo sintético: saldo observado em 31/12 de R$ 10,01, abertura importada
de R$ 12,34 e movimento normal de R$ 0,25 em 01/01. Saldo registrado após o
dia R$ 22,60. Abertura posterior R$ 4,56 e movimento R$ 7,89.
Estorno de R$ 12,34 em fevereiro: saldo observado R$ 22,71. O dado bruto
e a apuração de débitos/créditos do período permanecem preservados.
O exemplo não decide se a abertura representa implantação ou duplicidade.

Não é geração do I155 ou I157. O saldo inicial ECD e a identidade de
conta do livro anterior permanecem nulos. Necessitam fonte oficial e
mapeamento explícito, inclusive mudança de plano/centro e continuidade
de exercício; não inferir da descrição, de código Prosoft, do total
balanceado ou da soma histórica. Não valida no PGE, não assina nem transmite.
