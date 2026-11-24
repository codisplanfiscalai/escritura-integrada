# Recepção fiscal dos clientes

## Fluxo do escritório

Cadastre um CNPJ na empresa ativa e uma credencial por origem no menu Integrações. O Escritura associa essa credencial à empresa, ao CNPJ do cadastro, ao usuário delegante, às permissões vigentes e à validade. Para uma filial, use um estabelecimento ativo do cadastro de mestres. Na criação da credencial, informe `establishment_id` e o escopo exclusivo `assisted:ingest`. O pareamento retorna o CNPJ dessa filial. A desativação impede novos envios; a prévia grava o vínculo do estabelecimento no documento. O rótulo ERP/Agente é informativo; a autoria auditável é o ID da credencial.

Em **Fiscal → Apuração assistida → Recepção de integrações**, abra o protocolo. Confira cada arquivo, a versão do leiaute, o motivo de revisão e a competência. A publicação interna dá acesso ao acervo somente a usuários autorizados. Selecione arquivos disponíveis e gere a prévia. Em **Importações fiscais**, confira os itens, ajuste o CFOP e as datas e confirme a escrituração em lote. A confirmação revalida competência, cancelamentos e versões em transação. Documentos recebidos em ambiente de teste não são encaminhados por essa tela à escrituração.

**Documentos e Fisco** identifica valores do XML, cálculos internos e retornos processados. A visão **Escriturado** continua utilizando os lançamentos e as memórias da competência. Um campo ausente permanece sem valor. A credencial de recepção nunca inicia uma consulta ou transmissão fiscal.

## Credencial e protocolo do ERP

`GET /integrations/v1/companies/{id}/batches/binding` confirma o CNPJ autorizado. Para todos os endpoints externos, use `Authorization: Bearer <credencial>` sobre HTTPS. Envie os bytes originais, até 8 MiB por requisição, a `POST /integrations/v1/companies/{id}/batches`. Informe na query `establishment`, `env` (`beta-producao` ou `piloto-producao-restrita`), `filename` e `origin` (`ERP` ou `Agente`). Use um ZIP para vários arquivos. Um HTTP 202 confirma o commit dos bytes originais com SHA-256, protocolo, estabelecimento e ambiente. A análise fiscal é posterior. Consulte `GET /integrations/v1/companies/{id}/batches/{protocol}` com a credencial emissora.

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

Para uma **nova stack isolada**, copie `deploy/recepcao-teste/compose.yaml` e `.env.example` para a pasta da stack, salve a configuração como `.env`, defina uma senha de pelo menos 16 caracteres para o PostgreSQL. O exemplo já contém o digest da imagem verificada no [teste de publicação](https://github.com/codisplanfiscalai/escritura-integrada/actions/runs/45379727540). Prepare `./data/app` e `./data/cofre` para o UID/GID 10001 e `./data/postgres` para o usuário da imagem de PostgreSQL; o cofre deve ter modo 0700. Configure HTTPS no proxy que alcança a porta privada da aplicação. O banco usa PostgreSQL 17, sem fallback, e somente a aplicação expõe porta. Para o primeiro schema ou a migração de uma instalação existente, siga o procedimento de inicialização ou migração em [PostgreSQL operacional](POSTGRES_OPERACIONAL.md). A stack de ensaio usa três binds relativos e não deve apontar para os dados de produção.

Veja também o [guia de instalação do agente](../agent/README.md). A homologação dos retornos oficiais e a assinatura dos pacotes de distribuição pertencem aos respectivos ambientes e identidades de produção.
