# Recepção fiscal dos clientes

## Fluxo do escritório

Em **Empresas → Editar empresa → Monitor Escriture**, configure cada instalação por estabelecimento. A aba oferece download para Windows, emissão, renovação e revogação de token, seleção dos serviços e UF, Ciência da Emissão e pastas de captura. A chave privada do certificado local pertence ao Windows da estação. Consulte [o guia do Monitor](../monitor/README.md).

Para o **ERP que envia diretamente ao servidor**, mantenha uma credencial de recepção por origem e vincule-a à empresa ativa em Integrações. O Escritura verifica CNPJ, usuário delegante, permissões vigentes e validade. Para uma filial, informe `establishment_id` e o escopo `assisted:ingest` ao criar a credencial. A autoria auditável é o ID da credencial.

Em **Fiscal → Apuração assistida → Recepção de integrações**, selecione **Somente recepção documental (ERP / Monitor)** para conferir a fila independente do ambiente da apuração e abra o protocolo. Confira cada arquivo, a versão do leiaute, o motivo de revisão e a competência. A publicação interna dá acesso ao acervo somente a usuários autorizados. Selecione arquivos disponíveis e gere a prévia. Em **Importações fiscais**, confira os itens, ajuste o CFOP e as datas e confirme a escrituração em lote. A confirmação revalida competência, cancelamentos e versões em transação. Documentos recebidos em ambiente de teste não são encaminhados por essa tela à escrituração.

**Documentos e Fisco** identifica valores do XML, cálculos internos e retornos processados. A visão **Escriturado** continua utilizando os lançamentos e as memórias da competência. Um campo ausente permanece sem valor. A credencial de recepção nunca inicia uma consulta ou transmissão fiscal.

## Credencial e protocolo do ERP que envia diretamente ao servidor

`GET /integrations/v1/companies/{id}/batches/binding` confirma o CNPJ autorizado. Para os endpoints do ERP descritos nesta seção, use `Authorization: Bearer <credencial>` sobre HTTPS. Envie os bytes originais, até 8 MiB por requisição, a `POST /integrations/v1/companies/{id}/batches`. Informe na query `establishment` e `filename`; opcionalmente `origin` (`ERP` padrão ou `Agente`). O modo padrão é `documental` (omita `env` ou informe explicitamente `env=documental`): envia ao Escritura, sem escolher ambiente ou credencial de apuração da Receita. Os modos legados explícitos `beta-producao` e `piloto-producao-restrita` continuam aceitos e têm protocolos separados. Use um ZIP para vários arquivos. Um HTTP 202 confirma o commit dos bytes originais com SHA-256, protocolo, estabelecimento e ambiente. A análise fiscal é posterior. Consulte `GET /integrations/v1/companies/{id}/batches/{protocol}` com a credencial emissora e o mesmo estabelecimento. Reenvio dos mesmos bytes no mesmo modo devolve o protocolo anterior, mesmo que o nome tenha mudado. Outro estabelecimento, mesmo com a credencial antiga, não pode obter o recibo. A resposta de binding indica `default_batch_mode` e `supported_batch_modes`. No recibo, `document_environment` identifica o ambiente da evidência XML processada quando comprovado, e `preparation_allowed` indica elegibilidade preliminar (revalidada no fluxo real). O modo documental aceita arquivos mistos: XML de produção e teste permanecem separados; EFD e TXT não ganham ambiente fiscal artificial. Teste permanecerá disponível apenas para consulta. A disponibilidade da nota não atesta escrituração nem crédito.

O worker reabre a fila após queda, mantém revisões com hash distinto e valida os membros do ZIP antes de disponibilizar qualquer um deles. O mesmo arquivo pode aparecer em recibos de origem distintos. As projeções do painel conciliam chave, conteúdo e origem. Um evento sem XML do destinatário aguarda o documento que prova o vínculo. Resumos, envelopes sem autorização, versões desconhecidas e arquivos inválidos exigem revisão. O validador verifica estrutura, ambiente, titular, chave e protocolo conforme o leitor disponível. A recepção por ERP não comprova assinatura XML, aprovação de XSD completo ou reconhecimento pelo Fisco.

O leitor SPED desta entrega cobre EFD ICMS/IPI 020. Outros SPED seguem para revisão. Para TXT próprio, em **Modelos e leiautes**, cadastre assinatura, versão, separador e campos por empresa. A primeira linha deve ser `ESCRITURA|assinatura|versão|CNPJ`. A segunda contém os títulos configurados. As linhas seguintes representam documentos de uma competência, data ISO, valor decimal com ponto e direção `incoming` ou `outgoing`. Valores recebidos não presumem crédito fiscal.

## Modelos e memória de cálculo

Em Parâmetros fiscais, monte um modelo com as regras conferidas. Em Modelos e leiautes, o administrador publica uma versão desse modelo e define espécie de documento e início da vigência. A empresa adere a uma versão e pode copiar um modelo pela operação existente ou manter regras específicas em seu próprio cadastro. Para cada item, uma regra da empresa tem prioridade sobre a regra do modelo vinculado. Em cada nível prevalece a maior especificidade nos filtros de regime, operação, CFOP, NCM, UF e município. Empates exigem revisão. A memória conserva versão, motivo, base e valor por item e tributo. A adesão ou alteração posterior preserva as memórias já emitidas.

A primeira fórmula interna atende itens NF-e/NFC-e com base declarada em gIBSCBS/vBC e alíquota parametrizada pelo escritório. Benefícios, créditos condicionados, diferimentos, regimes específicos e documentos sem base suportada exigem análise própria. O valor calculado no painel é uma estimativa. Regras calculadas não são lançamentos automáticos nem substituem o motor de escrituração.

## Fontes e ordem de adoção

| Ordem | Fonte e cobertura | Latência e confiabilidade | Operação e limites |
|---|---|---|---|
| 1 | ERP por API, documentos e eventos que o cliente exporta | Imediata após entrega local e commit do servidor; recibo rastreável | Credencial por origem, retries e lotes de até 8 MiB. Depende da integração do ERP. |
| 2 | Pastas locais ou de rede autorizadas | Varredura periódica; fila recupera quedas de rede | Inclui somente arquivos colocados nas pastas. A conta do serviço precisa de leitura. |
| 3 | Distribuição DF-e / ADN já presentes no Escritura | Disponibilidade depende de autorização, NSU, eventos e processamento do serviço | Reusar os cursores e ambientes atuais; não iniciar coleta por efeito de upload. |
| 4 | Armazenamento de objetos ou drive autorizado | Dependeria de eventos do provedor ou listagem paginada | Validar provedor, escopo mínimo, rotação de chaves, retenção, custo de listagem e manutenção antes de ativar. |

Para o futuro cadastro global de fontes, adote tipo, formatos/versões suportados, capacidade de obter eventos e modo de sincronização. Na empresa, associe CNPJ, ambiente, permissões, referência à credencial, última sincronização e cursor. Objetos de configuração de uma empresa devem conter apenas referências aos seus próprios segredos. Nenhum novo conector de fornecedor está ativo.

A Receita descreve as consultas oficiais da CBS como assíncronas. A chegada do XML local e o processamento do retorno oficial têm horários e credenciais próprios. Consulte a documentação vigente sobre cotas e janelas incrementais. [Documentação CBS](https://docs.receitafederal.gov.br/apuracao-cbs/) · [Perguntas frequentes](https://docs.receitafederal.gov.br/apuracao-cbs/faq.html)

## Docker / Dockge

Para uma **stack nova de homologação**, copie `deploy/recepcao-teste/compose.yaml` e `.env.example` para a pasta da stack. Salve a configuração como `.env` e defina uma senha exclusiva de pelo menos 16 caracteres para o PostgreSQL. O exemplo usa a imagem de homologação `develop` do GHCR. O pacote Dockge desta entrega fixa a imagem por digest e traz uma senha gerada para a nova stack.

Prepare `./data/app` (0750) e `./data/cofre` (0700) com UID e GID 10001 e crie `./data/postgres` para o banco. Na primeira instalação, execute na pasta da stack:

```sh
docker compose up -d --wait postgres
docker compose run --rm --no-deps app python -m app.postgres_transfer initialize
docker compose up -d app
```

Configure HTTPS no proxy que alcança a porta privada da aplicação. O banco usa PostgreSQL 17 e somente a aplicação publica porta. Em uma instalação existente preserve o arquivo `.env`, os diretórios e as credenciais do banco. A migração de dados existentes segue o procedimento de [PostgreSQL operacional](POSTGRES_OPERACIONAL.md).

A homologação dos retornos oficiais e a assinatura dos pacotes de distribuição pertencem aos respectivos ambientes e identidades de produção.
