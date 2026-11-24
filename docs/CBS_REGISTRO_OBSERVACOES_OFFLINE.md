# CBS: registro de observações e cobertura declarada, somente offline

Incremento sobre o checkpoint exato recuperado `e3003fd0bea41fe2eb49c1463a880efd3cb124ea`,
cujo pai é develop `dfc3ff34efb0709eebc721783fc73981854656a5`.
A origem verificada em `cbs-checkpoint-verify-20261123/repo` não foi alterada.
Branch local isolada `feat/cbs-observation-register-local`.
Sem AGENTS.md ou skills locais pertinentes nas árvores consultadas.

## Contrato executável

`app/cbs_observations.py:register_observations(attempts)` recebe uma lista/tupla
de tentativas já disponíveis. Cada tentativa tem exatamente:

```python
{
    'raw': raw_bytes_or_none,
    'context': {
        'environment': 'synthetic',  # declaração, não inferência por URL
        'query': 'debito',           # ou credito
        'version': '1.3', 'schema_version': '1.0.0',
        'ni': '12345678', 'ticket': 'SYNTHETIC-TICKET',
        'observed_at': '2026-11-23T00:00:00Z',
        # niConsumidor e coverage são opcionais; ausência fica desconhecida.
    },
    'outcome': 'received',  # ou error, missing, expired
    'source_ref': 'synthetic/local-file',  # None se não conhecida
}
```

O contexto aceita os campos acima e `niConsumidor`, `coverage`, sem campos de
autoridade inventados. `coverage` pode preservar `status`, `start`, `end`,
`continuity_proven`, `evidence_ref`, `mode`, `last_completed_at`, `request_at`.
São declarações textuais/booleanas/null, não resultados autenticados.
`status=complete` ou `continuity_proven=True` não elevam a cobertura a comprovada.
Janela ausente/incompleta/invertida rende diagnóstico sem eliminar o bruto válido.
`mode=current_month` e `bounded_incremental` descrevem o recorte declarado,
sem calcular cursor ou inferir datas. Início posterior à conclusão anterior
declarada sinaliza lacuna; não reconstrói o intervalo nem prova continuidade.

A função reutiliza `normalize_return` e os mesmos schemas/digests fixados do
checkpoint, sem alterar esse leitor nem `compare_returns`. Não aceita um objeto
normalizado com `status=valid` como prova: os bytes são lidos e validados novamente.
`accepted_offline` significa somente que passaram as verificações locais do
leitor. `source_authenticity_verified` permanece false, inclusive com source_ref.
Não se prova conclusão remota, autorização empresarial ou efetividade fiscal.

## Saída e política conservadora

| Parte | Conteúdo e garantia do ensaio |
| --- | --- |
| `receipts` | Escopo integral declarado, horário de recepção/observação, resultado, fonte e cobertura. Repetição exata idempotente; recepção posterior do mesmo artefato fica separada |
| `artifacts` | Bytes/hash exatos, status do leitor, fonte, tíquete, geração, contribuinte e consumidor separados, janela declarada, posições e seus hashes. Versões não suportadas, corrupção e escopo divergente ficam arquivados como não aceitos |
| `positions` | Referências por artefato/índice, identidade ambiente/fluxo/ni/niConsumidor/revisão/schema/PA/origem/modelo/chave e janela integral. Nada é somado ou selecionado como vigente |
| Conflitos | Mesmo instante de atualização com conteúdo incompatível, ou identidade emissão/registro divergente: conflito explícito. Duplicatas dentro do arquivo são mantidas e avisadas |
| Atraso | Arquivo ou recepção posteriores não substituem atualização de documento mais recente. Todos permanecem. Múltiplos instantes recebem aviso de ausência de precedência atestada |
| Vazio/falha | Não removem registros antes observados nem fabricam zero. Datas/idade/origens continuam disponíveis; não há saldo atual confirmado |

`selected=None`, `effective_position_verified=False`, cobertura/base oficial
completa false e os indicadores de cálculo, contabilização, saldo final e
transmissão false são invariantes desta nova API, mesmo para um único registro.
A ordem de arrays usa identidades determinísticas, não precedência fiscal.
Strings temporais brutas permanecem; diferenças de representação/conteúdo podem
gerar conflito conservador. Não há normalização corretiva de fatos de origem.

Para atualizar o ensaio, o chamador fornece as tentativas anteriores e as novas.
Não é storage durável ou serviço concorrente: descartar a lista anterior perde
o histórico do chamador. A função não busca dados faltantes, não escreve a lista
de entrada e não escolhe uma fotografia fiscal efetiva. Retornar dados mutáveis
em cópias não torna o chamador um arquivo autenticado.

## Limites explícitos

Máximo256 tentativas,16MiB de bytes somados (inclusive repetidos),4KiB de
metadados por tentativa e50.000 posições aceitas no conjunto. O leitor anterior
mantém8MiB/50.000 posições por arquivo. Excesso ou envelope de controle inválido
gera ValueError sem retorno parcial; o chamador continua com seus dados intactos.
São limites estruturais de entrada/complexidade, não garantia medida de RSS.
Sem ensaio de escala/performance. Dicionários/agrupamentos e ordenações são
limitados pelo conjunto; não há busca quadrática por pares de atualizações.

## Fontes e semântica

[Débitos](https://docs.receitafederal.gov.br/apuracao-cbs/debito.html) e
[créditos](https://docs.receitafederal.gov.br/apuracao-cbs/credito.html), revisão1.3
de13/11/2026, distinguem geração do arquivo, atualização do registro, contribuinte,
consumidor, apurado e demais estados. O retorno é de inclusões/atualizações da
janela; não documenta exclusão por omissão ou substituição de todo o inventário.
Os schemas anunciados1.0.0/Draft2020-12 não fornecem janela/predecessor/ambiente.

A [FAQ](https://docs.receitafederal.gov.br/apuracao-cbs/faq.html), questão13,
delimita a janela: havendo conclusão recente sem erro, desde a última, limitada
a8 dias; sem conclusão em3 meses, desde o início do mês corrente. Vazio não
prova histórico completo. Arquivo expira até48h após pronto; quatro solicitações
por API/dia/credencial. Nenhuma solicitação foi feita.

Schemas/digests canônicos preservados:

- Débito `42bf658516dda2133be334a13d07c158a10ce66ef9e3872e3053cf2b985f89a8`.
- Crédito `cb13b7e690f87602f035c7c29a0ecbf8401de216144ec0370d49ab715614c482`.

São hashes dos arquivos canônicos usados, não dos corpos HTTP. Fontes e revisão
continuam no manifesto anterior. A matriz documental de23/11 foi confrontada
com o checkpoint recuperado; o registro não adota a seleção por maior
`atualizacao` do comparador anterior como regra oficial. Esse comparador ficou
intacto por compatibilidade e não é chamado pela nova API.

## Duas visões e próximos passos

O acompanhamento local de documentos/eventos autorizados deve funcionar antes
da escrituração, sem depender de retorno CBS. Não foi implementado nem conectado
painel nesta etapa. Não é espelho oficial ou atualização em tempo real da Receita.

O confronto dos escriturados exige apuração própria por item, com regras/fontes
e cobertura comprovadas. Valores XML declarados e valores oficiais não substituem
esse cálculo. Este registro não fornece valores a `TaxAssessmentMixin`, não gera
crédito, pagamento, ajuste ou baixa. Não cria rota, UI, banco, cliente HTTP,
credencial, webhook ou job.

Menor próximo passo: validar a proveniência, conclusão e recorte pelo futuro
chamador autorizado, autenticar a memória local de cálculo por item e só depois
conectar o confronto. Persistência de evidências, provas de continuidade e
política oficial inequívoca de atualização/exclusão continuam pendentes. A
homologação futura Piloto/Beta exige autorização e ambiente oficial adequado;
o ensaio local não a executa nem a presume.

## Reprodução

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests python3 -m unittest test_cbs_observations test_cbs_returns test_fiscal_analytics -v
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m scripts.probe_cbs_observations
```

O probe usa somente os JSONs sintéticos já fixados: débito NF-e55, crédito
NFS-e91, replay e expiração. O registro em memória mantém bytes; o relatório
imprime apenas hashes/tamanhos, metadados e posições, sem reproduzir bytes brutos.
Os testes verificam independência da ordem, replay, atraso, conflito, escopo,
janela, vazio, falha, revisão desconhecida/corrompida, omissão-zero dentro de
registro presente, estágios separados, limites, isolamento de cópias e fixtures
inalteradas. Bloqueiam socket, SQLite e gravações durante a função.

Não executados: suíte integral, UI/HTTP/PG, banco real, conector fiscal, cálculo
legal completo ou homologação. Sem push/PR/merge/release/deploy/transmissão.

## Resultado local em23/11/2026

Baseline:32 testes em0.315s. Código final:52 testes em0.455s, sem falhas/erros/skips (20 novos e32 regressões). AST e diff check passaram. Probe:3 recepções únicas (replay removido),2 artefatos aceitos e2 grupos, todos sem seleção efetiva. Relatório SHA-256 `0510c13843c921f844701ed4dae16cad2705334681f49f808a1f225c5688895c`.
