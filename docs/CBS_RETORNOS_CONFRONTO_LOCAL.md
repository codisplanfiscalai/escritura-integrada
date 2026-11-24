# CBS: retornos v1.3 e confronto documental offline

Incremento local independente sobre develop oficial
`dfc3ff34efb0709eebc721783fc73981854656a5`, confirmado em 22/11/2026.
A PR #89 e `ESCRITURACAO_RECEPCAO_SPED_APURACAO.md` permanecem intactos.
Não depende das cadeias locais SPED/NF-e/FCP/0150 ausentes, nem as reconstrói.

## Entrega e fronteira

`app/cbs_returns.py` lê bytes JSON já disponíveis, normaliza débitos/créditos e
confronta posições documentais com resultados locais por item explicitamente
fornecidos. Nenhuma rota foi adicionada e o produto não passou a acessar CBS.
Não há cliente HTTP, credencial, login, webhook, consulta autenticada, banco,
escrituração, ajuste, fechamento, operação RAD ou transmissão neste módulo.
A única rede desta tarefa foi a leitura pública de documentação pela ferramenta
de pesquisa, separada do código. Nenhum documento real foi utilizado.

Isso prepara a apuração assistida, mas **não implementa cálculo tributário CBS
novo nem transforma a posição da Receita em cálculo próprio ou saldo final**.
Os itens locais da fixture são resultados sintéticos, não alíquotas ou regras
legais homologadas. O confronto soma apenas resultados locais já apurados e
comprovados no contrato; não calcula imposto a partir do retorno oficial.

## Schemas efetivamente usados

Fontes primárias: [débitos](https://docs.receitafederal.gov.br/apuracao-cbs/debito.html),
[créditos](https://docs.receitafederal.gov.br/apuracao-cbs/credito.html), revisão
**1.3 de 13/11/2026**, schema divulgado como **1.0.0 / Draft 2020-12**.
Consulta em 22/11/2026. `app/cbs_reference/manifest.json` fixa procedência e hashes.

| Schema | URL oficial | SHA-256 dos bytes canônicos usados |
| --- | --- | --- |
| Débito | https://docs.receitafederal.gov.br/apuracao-cbs/schemas/debito-retorno.schema.json | `42bf658516dda2133be334a13d07c158a10ce66ef9e3872e3053cf2b985f89a8` |
| Crédito | https://docs.receitafederal.gov.br/apuracao-cbs/schemas/credito-retorno.schema.json | `cb13b7e690f87602f035c7c29a0ecbf8401de216144ec0370d49ab715614c482` |

Os JSONs oficiais foram obtidos pela leitura pública e materializados por
serialização canônica (`sort_keys=True`, `indent=2`, UTF-8 e LF final). **Esses
hashes identificam os arquivos efetivamente usados, não os bytes HTTP originais**.
O conteúdo do schema foi preservado; não foram inseridos defaults. Alteração de
hash é recusada. Versão desconhecida é arquivada como não suportada, sem aplicar
silenciosamente a regra atual. O leitor implementa somente o vocabulário fechado
desses schemas, com formatos temporais estritos; não é uma biblioteca genérica
Draft 2020-12. Os testes cruzam os exemplos sintéticos também com o
`jsonschema.Draft202012Validator` instalado no executor, sem referência remota.
`jsonschema` é usado apenas nesse teste, sem nova dependência do produto.

## Matriz de preservação e comparação

| Dimensão | Comportamento real |
| --- | --- |
| Arquivo original | Bytes íntegros e SHA-256 no normalizador; fixtures e relatório mantêm seus hashes. O módulo não persiste nem altera arquivos |
| Identidades | `ni` base de 8 dígitos é conferido contra o contexto; `niConsumidor` CPF/CNPJ do detentor da credencial é preservado separadamente, inclusive procurador distinto |
| Ambiente e consulta | Ambiente é declarado, nunca deduzido de URL; débito/crédito e versões/schema são explícitos, sem autorização empresarial inferida |
| Documento | PA, origem, modelo e chave permanecem juntos; NF-e 55 e NFS-e 91 vêm do campo documento, não do prefixo da chave. Schema genérico permite chave de 1 a 100 caracteres; não se impõe 44 à NFS-e |
| Tempo/origem | Tíquete, emissão, registro, atualização, geração, observação e hash permanecem na trilha. Há limite de 8 MiB e 50 mil posições por arquivo, sem resultados truncados apresentados como completos |
| Valores | JSON usa Decimal exato, sem float/rounding monetário. Campos obrigatórios ausentes/precisão inválida tornam o arquivo inválido, preservando bruto/hash |
| Omissão monetária | Só um campo monetário opcional omitido dentro de documento presente recebe valor semântico "0.00", com `present=false` e base `omitted_zero_document_present_v1.3`; zero declarado fica distinguível. Documento/janela ausente nunca vira zero |
| Débito | Apurado, saldoDevedor, excedente, inexigível, suspenso, pagamento antecipado e extinto continuam em campos distintos |
| Crédito | Apurado, aApropriar, apropriado, utilizado, restabelecido, saldoCredor e demais estados continuam em caminhos distintos; nenhum estágio é somado a outro |
| Histórico | Atualizações da mesma dimensão formam histórico; a posição única mais recente não é somada às anteriores. Identidade incompatível ou conteúdo conflitante no mesmo instante fica inconclusivo |
| Idempotência | Mesmo bruto/escopo não cria outra posição; observações posteriores do mesmo arquivo são preservadas. Ambiente, consumidor, origem, período, modelo/chave ou versão diferentes não são colapsados |
| Base local | Exige `basis=local_rule_results`, campo `cbs.apurado`, fingerprint, versão documental, itens esperados únicos/completos, fonte e versão de regra por resultado e alinhamento com emissão/atualização confrontadas |
| Confronto | Igual/diferente apenas de apurado por documento/dimensão. Falta, ambiguidade, fonte declarada XML em vez de cálculo local, cobertura duvidosa ou versão não suportada: inconclusivo, sem delta inventado |

O contexto de janela e as provas locais são **declarações do chamador no ensaio**;
não são autenticadas por um banco ou pelo Fisco. São cópias separadas dos objetos
de entrada. Um futuro adaptador deve verificar esses fatos antes de construí-las.
`complete_official_base=false`, `fiscal_calculation_created=false`,
`accounting_created=false`, `final_balance_calculated=false` e `transmitted=false`
permanecem explícitos no relatório. Igualdade numérica não é homologação fiscal.

## Janela, ambientes e limite do ensaio remoto

A documentação de débitos/créditos limita a consulta incremental à última
conclusão recente, no máximo oito dias; sem conclusão nos últimos três meses,
o início é o primeiro dia do mês corrente. O módulo não calcula cursor nem
prova continuidade. Janela vazia, interrompida, expirada, sem datas ou sem prova
de continuidade não estabelece cobertura histórica, ausência de documento ou
saldo zero; registros locais sem posição retornada ficam sem correspondência.

A [FAQ oficial](https://docs.receitafederal.gov.br/apuracao-cbs/faq.html) fixa
quatro solicitações por API/dia/credencial e disponibilidade do arquivo por até
48 horas após pronto, respeitando a expiração informada. Nada disso é executado
ou agendado aqui. Os contratos rotulam as URLs CBS como produção; não foi
inventada URL de homologação nem implementado fluxo de solicitação/download.

O [comunicado oficial de 20/11/2026](https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/novembro/receita-federal-amplia-acesso-ao-ambiente-de-producao-restrita-do-piloto-da-cbs)
amplia o Piloto a pessoas jurídicas elegíveis, sem indicação/convite prévio,
com autorizações operacionais próprias. O Piloto produção restrita usa apenas
DF-e de homologação; Beta produção recebe documentos reais. Essa abertura não
prova acesso de uma empresa, disponibilidade de endpoint ou permissão de uma
filial para toda a base. Nenhum portal foi acessado com login ou certificado.

## Reprodução e resultado verificável

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m scripts.probe_cbs_returns
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 -m unittest test_cbs_returns test_fiscal_analytics
```

As duas fixtures de retorno, contextos e cálculos locais estão em
`tests/fixtures/cbs_returns`. O relatório reproduzido compara NF-e 55 débito
local 30,00 contra apurado 30,00 (igual), e NFS-e 91 crédito local 31,00 contra
apurado 30,00 (divergente). Os demais estágios não são a base dessa comparação.
Relatório SHA-256: `9e6477d0cfd036765bc761bf298600df402d01bfa27edc39d353c33bf1accee5`.

**32 testes passaram em 0,287 s, sem falhas/erros/skips**: 16 novos e 16 regressões
puras de analíticos fiscais. Incluem schemas/digests, precisão, NF-e/NFS-e,
versões, contribuinte versus consumidor, escopo, atualização sem soma,
idempotência, conflito/empate, igualdade/divergência, ausência/zero, vazio,
expiração/interrupção, estágios de crédito, cobertura local e limites.
O teste proíbe socket, conexão SQLite e escrita durante leitura/confronto.
Outro executa o relatório duas vezes e verifica hashes dos quatro JSONs intactos.
AST e `git diff --check` também são conferidos. Nenhum cliente HTTP ou API
local autenticada foi usado pelos testes desta etapa.

Não executados: suíte integral da aplicação, regressões HTTP/UI, PostgreSQL real,
conector remoto CBS, homologação Piloto/Beta, cálculo legal completo ou dados
reais. Não se declara hash de banco real: o ensaio não abre banco e o teste
recusa a conexão. O próprio catálogo oficial pode evoluir; novos hashes/versões
exigem revisão, não atualização automática.

## Menor etapa de integração e apuração própria

O domínio existente `TaxAssessmentMixin._assessment_snapshot` preserva regra,
versão, documento/versão, `item_indices`, base conferida e `result_cents`; sua
fórmula atual é local e separada de ajustes/saldo. O perfil de serviços da PR #89
preserva bases declaradas ISS/PIS/Cofins, não implementa sozinho cálculo CBS.
Uma seleção de vários itens com resultado agregado não comprova valores de cada
item: não pode ser rateada por suposição para preencher este contrato.

O próximo incremento é um adaptador de leitura transacional autorizado que
reúna memória local CBS por item, regras/fundamento/vigência e versões reais,
comprove cobertura documental e faça mapeamento explícito para base CNPJ, PA,
modelo (inclusive NFSE interno para 91) e origem do retorno. Se essa memória
não existir ou não for CBS comparável, permanece inconclusivo: primeiro é preciso
implementar/conferir o cálculo próprio e sua cobertura, sem copiar apurado da
Receita nem inferir crédito/compensação. Depois se integra persistência de
arquivos/histórico e se homologa com dados sintéticos no ambiente oficialmente
permitido e credenciais expressamente autorizadas. Nenhuma dessas próximas
etapas foi implementada ou autorizada operacionalmente por este ensaio.
