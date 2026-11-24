# Escrituração de serviços prestados e tomados

## Base da implementação

A revisão partiu de `develop@4c56c27` (0.9.1-dev.2). As PRs #84, #86, #88 e #89 já integravam o transporte mTLS, o acervo de XMLs do ADN, os retornos da distribuição NF-e, o leitor nacional de serviços e a confirmação fiscal. A PR #90 integrou PostgreSQL operacional e a #91 integrou a Apuração Assistida.

| Componente | Situação encontrada |
| --- | --- |
| Distribuição e A1 | O cofre da empresa, o verificador de identidade do certificado, o recibo por tentativa e a transação do cursor já existem. O botão de consulta ainda depende da janela de espera no cliente. |
| NFS-e nacional | O leitor identifica prestador e tomador e preserva os dados declarados. O vínculo de estabelecimento, a história de perfis por vigência e a trilha de eventos exigem tratamento adicional. |
| Escrituração | A importação oferece prévia, seleção e confirmação. A apresentação do livro de mercadorias ainda inclui documentos de serviço. |
| Contábil | O plano da empresa, os modelos vigentes, o diário, a validação de partidas e o estorno são reutilizáveis. É necessário tratar a composição das retenções e distinguir pagamento de reconhecimento por competência. |
| Origem e conferência | Um XML idêntico pode chegar pela distribuição ou por arquivo. O hash verifica bytes. O registro deve conservar os dois recebimentos e a chave fiscal. |

A referência funcional fornecida foi conferida no arquivo `nfse_rebuild_relay_20261104.txt` (SHA-256 `6e40ee6e0f003f835d97244627370f9f61995ee5953a60222b3d525c57b7cdc1`), especialmente `src/nfse/adn.py` e o OpenAPI de contribuintes. O cliente usa o NSU exclusivo, `lote=true`, o CNPJ de consulta quando aplicável e o XML compactado retornado pelo ADN.

### Contratos públicos consultados

- [Manual do contribuinte ADN v1.1 de 03/11/2026](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual/manual-municipios-apis-adn-sistema-nacional-nfs-e-v1-1-20261103.pdf)
- [URLs de produção e produção restrita por serviço](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/apis-prod-restrita-e-producao)
- [Leiautes e esquemas XSD de produção](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual)
- [Documentação de homologação](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/producao-restrita)
- [NT 2014.002 v1.40 de distribuição NF-e](https://www.nfe.fazenda.gov.br/portal/exibirArquivo.aspx?conteudo=uWO2d%2FgTuWg%3D)
- [Orientações da Receita Federal sobre EFD-Contribuições](https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/perguntas-frequentes/sped/efd-contribuicoes/efdc)

- [FAQ nacional v1.4 de 18/11/2026, suspensão do PDF governamental e geração local do DANFSe](https://www.gov.br/nfse/pt-br/perguntas-frequentes/perguntas-frequentes-nfs-e-v1-4-20261118.pdf)

## Operação

1. Em Fiscal → Escrituração e documentos → Serviços, escolha empresa, estabelecimento, competência e Prestados ou Tomados. O recebimento do XML aparece antes da confirmação fiscal. O CPF/CNPJ na DPS e o estabelecimento determinam a operação. Intermediação exclusiva permanece em revisão.
2. Em **Perfis por vigência**, publique o critério fiscal e, quando aplicável, vincule o modelo contábil da empresa e as contas analíticas das retenções. O perfil aplicado fica registrado na nota. O valor contábil, a base e o ISS retido podem compor um perfil enxuto. A nota preserva os demais campos e o XML integral.
3. Use **Conferir** para examinar os valores, origens, versões, situação e eventos. Confirme individualmente, por seleção ou por competência. Consulte também os documentos a partir de DF-e e NFS-e Nacional. O acervo indica os resumos e eventos e mantém acesso ao XML. A representação em PDF é gerada localmente para conferência.
4. Em **Integração Contábil → Serviços**, confira as partidas, as retenções e o líquido antes de confirmar. O modelo contábil precisa ser válido para o sentido da operação e a data. Confira os relatórios Prestados, Tomados, Retenções, Pendências e Fiscal × Contábil. O estorno decorrente de evento exige justificativa, permissão e período aberto. Uma correção em mês posterior aparece nesse mês.
5. No cadastro da empresa, os parâmetros da recepção mostram o último NSU de cada serviço, ambiente e inscrição consultada. O ajuste manual exige confirmação e motivo. Um valor maior pode deixar uma faixa sem coleta. O acervo, o histórico da alteração e os XMLs já gravados são preservados.

### Migração e conferência em PostgreSQL

A aplicação aplica [a identidade do livro de serviços](../app/data/postgres/003_service_register.sql) e [o armazenamento da Apuração Assistida](../app/data/postgres/004_assisted_receipts.sql) em transação no início do servidor. O segundo ajuste cobre as tabelas do módulo que já estavam no desktop, além da reconciliação em backup e restauração do servidor. A implantação continua usando o compose e o ambiente do pacote da release com os volumes existentes. A imagem precisa conter esta alteração antes de ensaiar a atualização em homologação.

Faça uma cópia nativa antes do ensaio e guarde separadamente a chave do cofre montada nessa instalação. Restaure a cópia em uma base isolada de PostgreSQL 17. Na cópia, compare a quantidade de documentos, origens, lançamentos e a leitura do A1 antes e depois. Uma falha de migração reverte a transação. Em caso de divergência, preserve o banco de origem e repita na cópia após verificar a versão e o histórico de migrações. Para restauração lógica da aplicação, o comando de restauração cria outro schema e invalida as sessões copiadas.

Dentro da pasta que contém `compose.yaml` e `.env` do **ambiente de teste**, substitua os valores pelos IDs desse ambiente. O CNPJ abaixo é sintético.

```bash
docker compose exec -T app python -m app.service_reprocess \
  --empresa 3 --estabelecimento 11222333000181 --competencia 2026-11 --usuario 1
```

A simulação lê o acervo e identifica o que seria criado (`created`), vinculado (`linked`), ignorado (`ignored`) ou encaminhado para revisão (`review`). Em caso de original ausente ou hash divergente, confira a cópia do original. Após revisar a simulação, repita o mesmo comando com `--aplicar` para persistir os vínculos na competência aberta. Repita a simulação para verificar a idempotência. A confirmação fiscal e o lançamento continuam nas telas próprias. O script usa o banco configurado e a permissão do operador informado. Não existe etapa de instalação do script.

### Evidências sintéticas e reprodução

| Cenário | Evidência e resultado |
| --- | --- |
| Prestados e tomados | Duas notas de R$ 100,00 por papel. Em cada papel uma tem ISS retido de R$ 2,00, a outra tem líquido de R$ 100,00 e ISS retido não aplicável. O livro soma R$ 200,00 em cada papel. O relatório de retenções soma R$ 4,00. A diferença fiscal × contábil é zero. |
| Recebimentos concorrentes | Duas threads recebem o mesmo XML por API e transporte ADN simulado. Duas confirmações e duas integrações concorrentes deixam duas origens, um documento e um lançamento no PostgreSQL. |
| Continuidade da distribuição | Interrupção provocada na gravação do segundo XML. A transação desfaz arquivos e cursor. A retomada começa no mesmo NSU. Outros testes exercitam os cursores da matriz e da filial, os dois ambientes e o ajuste sem permissão. |
| Eventos e históricos | Evento de substituição chega antes da nota. A chave substituta é rastreável. Evento de cancelamento após contabilização exige correção explícita. O relatório reconhece a contrapartida no mês do estorno. |
| Regras e competências | Perfil por vigência e por estabelecimento, versão divergente de XML, intermediário, falta de conta, falta de evidência financeira e bloqueio da competência passam pelo fluxo de revisão. |
| Preservação e isolamento | A atualização parte do schema PostgreSQL v1 com A1 sintético criptografado, XML, documento, histórico e lançamento vinculados. O backup v1 é restaurado em outro schema para verificação. As notas 55, 65 e 57 mantêm o leitor e o destino próprios. |
| Apuração Assistida | Uma NFS-e com R$ 0,90 de CBS e R$ 0,10 de IBS declarados aparece na posição da empresa. A mera recepção não registra crédito apropriado nem escritura a nota. |


- [Prestados](evidence/servicos/prestados.png) · [Tomados](evidence/servicos/tomados.png) · [Conferência do XML](evidence/servicos/conferencia-xml.png) · [Fiscal × contábil](evidence/servicos/fiscal-contabil.png)
- [Casos de aceite no PostgreSQL](../tests/test_service_register_postgres.py) · [Captura pelo navegador com a API autenticada](../scripts/browser_service_register.py)
- Banco exigido pelos testes: PostgreSQL 17 descartável, com permissão para criar e remover schemas de teste. Cada caso cria um schema isolado. Em GitHub Actions essa suíte integra o job **PostgreSQL real · backend operacional e migração**.
- Com as dependências de teste e PostgreSQL instaladas e `ESCRITURA_POSTGRES_TEST_DSN` apontando para a base descartável, execute `PYTHONPATH=.:tests python -m unittest -v test_service_register_postgres`. Para refazer as telas, compile o frontend, instale Playwright com Chromium e execute `PYTHONPATH=.:tests python scripts/browser_service_register.py`. O caminho de um Chromium já instalado pode ser informado em `ESCRITURA_TEST_BROWSER`.

O PostgreSQL, o código da aplicação, sua API e o navegador são reais nesses ensaios. Os CNPJs, notas, eventos e o A1 são sintéticos. Os recibos e falhas de rede foram simulados. A verificação oficial feita nesta entrega foi documental. A autenticação com A1 habilitado, a delegação do contribuinte, o comportamento remoto por ambiente e a conferência de exemplares autorizados dependem de homologação assistida. Os relatórios CSV, XLSX e PDF são gerenciais. A escrituração de NFS-e fica disponível para integrações específicas com regras aplicáveis, inclusive a Apuração Assistida. O módulo não habilita arquivo oficial de obrigação sem leiaute validado para a competência.
