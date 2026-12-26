# Separação das origens de recepção

Na importação fiscal, os documentos com XML da origem ERP/API e do Monitor/Agente
têm opções independentes. O parâmetro de API `source=monitor` permanece como
agrupamento legado de ambos. O endpoint anterior `/assisted/xml` também
aparece no acervo ERP, mesmo sem protocolo de lote. A origem é a registrada na
recepção (não comprova a identidade de um fornecedor externo).
NF-Stock mantém opção própria. Uma nota presente em duas origens aparece uma vez
em cada filtro e uma única vez no acervo geral; um evento isolado não transforma
a origem da nota. A seleção de uma origem é revalidada ao preparar a prévia.

Em Fiscal > Apuração assistida > Integrações, a fila documental ganhou filtro
Todas, ERP/API, Monitor/Agente e NF-Stock, independentemente do filtro de ambiente,
e mostra o CNPJ do estabelecimento ao lado de cada lote. A API aceita
`origin=all|ERP|Agente|NF-Stock`; o padrão continua sendo todas as origens.
A operação apenas consulta a recepção existente, não cadastra fornecedores
alternativos, baixa documentos externos, altera parâmetros de tributação,
confirma escrituração, nem gera contas a pagar. Sem alteração de esquema.
O catálogo global/personalizado de novas fontes e o cliente Rust/Tauri continuam
como trabalhos próprios, sem pressupor que a aplicação C# existente seja Tauri.
