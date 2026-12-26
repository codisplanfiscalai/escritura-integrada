# Escritura Integrada

Aplicação única de escrituração fiscal, contábil e financeira para o escritório. Empresa ativa e exercício por módulo acompanham documentos, partidas, títulos, conciliação e relatórios. A competência é escolhida na operação. Bloqueios mensais e demais restrições operacionais são opcionais por empresa e começam desativados.

[Releases estáveis](https://github.com/codisplanfiscalai/escritura-integrada/releases/latest) · [Pré-release contínua](https://github.com/codisplanfiscalai/escritura-integrada/releases/tag/develop) · [Builds](https://github.com/codisplanfiscalai/escritura-integrada/actions) · [Documentação de deploy](docs/DEPLOY.md)

[Auditoria do escritório: escrituração, paridade com os livros de origem, Federal, Social e agente IA](docs/AUDITORIA_ESCRITORIO.md)

## DF-e e NFS-e Nacional

No módulo Fiscal, **DF-e** e **NFS-e Nacional** têm menus e views próprios para o acervo da empresa ativa, emitidas/recebidas, versões, XMLs, recibos e CSVs de documentos/recepções. A1 e ambientes ficam em **Cadastro → Empresas → Recepção fiscal**. Receber ou baixar não escritura; integração e revisão são etapas distintas em Importações fiscais.

A consulta NF-e cobre distribuição do modelo 55 mediante A1 e solicitação explícita. A consulta ADN utiliza os endereços oficiais em produção e produção restrita, com cursor próprio por empresa e ambiente. CPF/A3, demais modelos e escrituração NFS-e não estão habilitados neste incremento. Não houve homologação fiscal externa. Consulte a [cobertura efetiva, versões, integridade e pendências](docs/RECEPCAO_ACERVO_VERSOES_20261117.md).

O [plano de implementação ADN e relatórios gerenciais](docs/PLANO_ADN_NFSE_GERENCIAL.md) descreve os incrementos de coleta durável, eventos históricos, índice, relatórios e implantação. Ele distingue as correções atuais das capacidades ainda planejadas.

A [automação de recepção](docs/RECEPCAO_AUTOMATICA.md) permite habilitar NF-e e NFS-e por empresa, com intervalos independentes e padrão de 24h, continuidade em segundo plano e retomada. NF-e emitida pelo próprio interessado exige os XMLs do emissor; não é fornecida pela distribuição nacional.

A [escrituração em lote a partir da recepção](docs/ESCRITURACAO_RECEPCAO_SPED_APURACAO.md) reúne XMLs no fluxo de conferência existente e acrescenta o leitor de NFS-e Nacional, perfil de serviços por empresa e visualização auxiliar. O menu **SPED** organiza obrigações fiscais e contábeis; o documento registra a cobertura entregue e os geradores integrais ainda necessários.


## Instalar no Windows ou macOS

Os instaladores desktop constam nos assets da [release estável](https://github.com/codisplanfiscalai/escritura-integrada/releases/latest) e da [pré-release de desenvolvimento](https://github.com/codisplanfiscalai/escritura-integrada/releases/tag/develop). A política atual publica binários Windows/macOS, pacotes Docker e imagens GHCR também em `develop`, após os testes completos:

- Windows x64: `EscrituraIntegrada-<versão>-windows-x64-setup.exe`, com atualização da mesma instalação, backup e migração da distribuição portátil. O ZIP continua disponível.
- macOS 15 ou posterior: `EscrituraIntegrada-<versão>-macos-arm64.pkg` para Apple Silicon e `...-macos-x64.pkg` para Intel, construídos e testados separadamente.

O aplicativo inclui Python, Qt/WebEngine, frontend e dependências; o uso normal dispensa terminal ou serviço Windows. Programa e dados ficam separados. A desinstalação preserva os dados. Encerre pelo menu **Sair** no tray/barra de menus antes de atualizar. **Abrir, Iniciar, Parar, Reiniciar, Configurações** e iniciar minimizado permanecem disponíveis.

Consulte [instalação, atualização e recuperação](docs/DISTRIBUICAO_DESKTOP.md). Os pacotes ainda não possuem Authenticode/Developer ID/notarização; os testes nativos não certificam Gatekeeper/SmartScreen. Confira os assets da tag escolhida: releases históricas conservam a distribuição de sua época.

## Executar com Docker

Use o pacote de deploy da release correspondente. Os ambientes ficam em diretórios separados:

- `deploy/production/`: produção, com imagem de release estável.
- `deploy/develop/`: homologação, com imagem da pré-release.

O pacote gerado contém `compose.yaml` e `.env`; no repositório, `.env.example` documenta as opções. Os serviços são consumidos como **imagens GHCR**, sem build ou montagem das fontes no servidor. A operação normal usa somente Compose, `.env` e armazenamento persistente; os comandos de inicialização e migração estão na imagem.

Preserve o `COMPOSE_PROJECT_NAME`, os caminhos e os volumes de uma instalação existente. Se o app já usa `./data/app:/data`, mantenha `ESCRITURA_APP_DATA_BIND=./data/app`; não troque o bind por um volume vazio. Sem caminho configurado, instalações novas usam `app_data` e `postgres_data`. O cofre A1 e o agente têm volumes privados próprios, que também devem ser preservados.

Na instalação nova, o app inicializa um schema PostgreSQL vazio. Se houver uma origem SQLite anterior, siga [o procedimento de migração](docs/POSTGRES_OPERACIONAL.md#primeiro-deploy-no-dockge-com-dados-anteriores) antes de continuar; não inicialize outra base nem reimporte dados por tentativa. Para iniciar ou atualizar uma stack já configurada:

```bash
docker compose pull
docker compose up -d
docker compose ps
```

O app usa `pull_policy: always` nos templates online da raiz e dos dois ambientes: `up -d` consulta o registro mesmo com imagem em cache. `:develop` acompanha a pré-release e `:latest` a main estável; produção mantém uma tag versionada por padrão. Stacks existentes precisam incorporar essa política no Compose utilizado pelo Dockge/CLI. A atualização depende de executar pull/up, sem atualização contínua automática. Consulte [o procedimento de atualização](docs/DEPLOY.md#atualizar-canais-móveis-no-compose-e-dockge).

**Sistema → Atualização da aplicação** permite consultar e baixar uma versão quando o serviço administrativo é instalado e autorizado separadamente. A busca segue a configuração já existente, sem oferecer troca de canal ou alterar a versão em uso. “Download concluído” não significa atualização aplicada. A instalação fica desativada por padrão; veja [escopo, segurança e pendências](docs/DOCKER_UPDATER.md).

**Apenas a porta da aplicação é publicada.** O endereço e a porta são configuráveis; o padrão de acesso é local. Os ambientes usam projetos e diretórios de dados separados. A interface, API e arquivos estáticos são atendidos na mesma origem.

O Compose atual exige **PostgreSQL** e não recorre a SQLite quando a conexão ou o schema falha. Desktop mantém SQLite por padrão. Redis, MySQL e MinIO seguem os perfis e integrações documentados; ativar um serviço não troca o backend. Os bancos permanecem na rede interna. Consulte [inicialização, migração e restauração PostgreSQL](docs/POSTGRES_OPERACIONAL.md); preserve os volumes, o cofre e as credenciais da instalação.

O pacote de imagens `EscrituraIntegrada-<versão>-linux-amd64-images.tar.gz` permite carregar aplicação, base e recursos da infraestrutura sem baixar as imagens no servidor de destino:

```bash
docker load -i EscrituraIntegrada-<versão>-linux-amd64-images.tar.gz
docker compose -f compose.yaml -f compose.release.yaml up -d --pull never
```

A visibilidade de um pacote GHCR é independente da visibilidade do repositório. Se a imagem estiver privada, o pull exige autenticação com permissão de leitura. O pacote offline usa as imagens já carregadas. As regras de segredos, perfis, volumes, atualização e verificação estão em [DEPLOY.md](docs/DEPLOY.md).

## Branches, versões e publicação

| Linha | Resultado |
|---|---|
| `main` | Versão SemVer estável, tag `vX.Y.Z` e release preservada |
| `develop` | Versão `X.Y.Z-dev.N` superior à versão da `main`; uma única pré-release/tag móvel `develop` |
| Pull request | Testes e validação de build; sem publicação |

Exemplo: com `main` em `0.4.0`, desenvolvimento publica `0.4.1-dev.N`. Ao promover `0.4.1` para a linha estável, desenvolvimento avança para pelo menos `0.4.2-dev.N`.

O pipeline calcula a versão, sincroniza os manifests, testa o núcleo e a interface, constrói os pacotes Windows/macOS e as imagens conforme a [política de entrega versionada](scripts/ci/delivery_policy.py), executa os respectivos smokes e publica assets com manifestos e SHA-256. A pré-release atualiza o mesmo marcador; releases estáveis não são reescritas. Uma publicação estável sincroniza a versão de desenvolvimento e solicita explicitamente seu novo workflow.

Workflows:

- `ci.yml`: validação de pull requests.
- `release.yml`: construção e publicação de `main`/`develop`, também com execução manual.
- `cache-cleanup.yml`: manutenção agendada ou manual dos caches do Actions, sem excluir releases estáveis.

Versionamento, concorrência, recuperação de falhas, caches e comandos de manutenção estão em [CI_CD.md](docs/CI_CD.md). O resultado de uma distribuição é comprovado pelo run e pelos assets publicados, não apenas pela presença de um workflow neste repositório.

## Agente integrado

Em **Sistema → Assistente · IA**, o administrador configura a chave da API e escolhe os modelos de conversa e transcrição em listas consultadas com essa credencial. A busca filtra a lista; **Atualizar lista de modelos** consulta novamente; salvar aplica a escolha. Os modelos retornados pela API podem ter capacidades diferentes, e a seleção não é substituída silenciosamente.

- Configuração exclusiva do administrador, na área de Sistema e protegida também na API. O chat não oferece parâmetros nem atalho de configuração.
- Respostas voltadas ao resultado, sem citações automáticas de manuais nem objetos JSON. Dados nativos aparecem em resumos e tabelas; ausência de registros é explícita.
- Arquivos prontos exibem nome, formato, tamanho e botão de download, inclusive durante o envio de outra mensagem. Falha no download permite nova tentativa.
- Interface neutra, sem marca do fornecedor, com o modelo selecionado no cabeçalho.
- Mensagens aparecem imediatamente, com estado e tempo de envio; a resposta acompanha a conversa aberta.
- Anexos exibem progresso real da transferência, confirmação e erro, mantendo os originais na aplicação.
- A gravação mostra estado e duração. Concluir inicia automaticamente a transcrição e acrescenta o texto ao rascunho; revise e envie. Cancelar descarta a captura.
- Operações respeitam empresa, contexto, permissões e confirmação nativos. Compartilhar resultados e análises exige autorização do usuário.

O motor admite adaptadores de provedores; a interface é neutra e o adaptador atualmente implementado permanece no backend. Isso não significa que qualquer API já seja compatível. [Parâmetros, cobertura e provas](docs/assistant/PARAMETROS-E-TEMPO-REAL.md).

### Atualizar o conjunto do agente

A ordem de entrega é **Core primeiro → integração no Escritura/PIGE360 → publicação → atualização da instalação**. Atualize os READMEs dos três projetos junto com cada mudança. O [manifesto](deploy/assistant-image.lock.json) mantém SDK, revisão e digest de referência para a validação e o pacote offline.

A imagem do agente é configurada no `.env`, como as outras dependências, tanto em desenvolvimento quanto em produção:

```dotenv
ASSISTANT_CORE_IMAGE=ghcr.io/wkarts/argws-assistant-core:latest
```

O serviço usa `image: ${ASSISTANT_CORE_IMAGE:-ghcr.io/wkarts/argws-assistant-core:latest}` e `pull_policy: always`. Toda release estável do Core publica `latest`; atualizar a stack consulta o registro. Para fixar uma versão ou digest, altere somente essa variável. A interface acompanha o SDK da aplicação e a integração informa incompatibilidade de versões; atualize aplicação e agente em conjunto.

**Stacks antigas:** substitua uma vez o digest literal em `services.assistant-core.image` pela expressão acima, configure `pull_policy: always` e acrescente a variável ao `.env`. Preserve nome do projeto, credenciais e volumes. Depois use Atualizar/Implantar no Dockge ou execute no diretório da stack:

```sh
docker compose pull app assistant-core
docker compose up -d app assistant-core
```

Recarregue o navegador e confira o modelo, envio, anexos e gravação. Reiniciar um contêiner não baixa uma imagem nova. A publicação no GitHub não atualiza automaticamente a instalação. Consulte o [procedimento completo de atualização](docs/DEPLOY.md), incluindo os demais serviços da stack.

## Recursos do aplicativo

As tabelas fiscal e contábil oferecem seleção individual/múltipla e operações em lote com prévia: exclusão física, conferência/escrituração fiscal e alterações restritas. Dependências não autorizadas bloqueiam o conjunto; períodos fechados bloqueiam apenas quando essa opção está ativada na empresa. Consulte [segurança, retenção das fontes e limites](docs/OPERACOES_EM_LOTE.md).

Contabilidade → **Plano de contas** oferece biblioteca global versionada, vínculo compartilhado sem cópia integral ou duplicação própria opcional por empresa, preservando contas distintas com classificadores repetidos. O intercâmbio JSON/Prosoft conserva o original e exige prévia. O modelo genérico independente de 73 contas permanece separado do plano real fornecido pelo escritório. Cargas incompatíveis com o plano ativo podem ser guardadas integralmente como referência. Consulte [formatos, revisão das propriedades e limites](docs/PLANO_CONTAS_INTERCAMBIO.md).

Na linha 0.8 em desenvolvimento, Fiscal → **CFOP e associações** oferece a referência completa do Anexo II consultado no CONFAZ, com 619 códigos e notas. A importação pode escriturar os documentos diretamente, com associações revisadas por empresa; a escrituração permite correções posteriores rastreáveis enquanto os períodos e efeitos vinculados permitirem. O fluxo de conferência individual continua disponível. Consulte [cobertura, origem, operação e limites](docs/ESCRITURACAO_FISCAL_0_8.md).

| Área | Disponível |
|---|---|
| Empresas e cadastros | Empresas, estabelecimentos, participantes, produtos, serviços e históricos; consultas CNPJ/CEP revisáveis, múltiplas IEs e versões |
| Documentos fiscais | Entradas/saídas, itens vinculados aos cadastros, revisão, escrituração com geração transacional de parcelas e contabilização por modelo, consulta da origem e reversão |
| Importações | Fiscal e extratos existentes; CSV contábil (partidas, saldos, contas) e financeiro (títulos) com menus/permissões próprios, seleção explícita e diagnóstico mensal |
| Auditor Fiscal | Python integrado: auditoria interna/avulsa, snapshots, XML/eventos, recálculos delimitados, catálogos XLSX/JSON revisados, achados/tratamento, reprocessamento e PDF/Excel; DANFE 55 em Python |
| Digitação contínua | Salvar e novo, padrões opcionais, Alt+N/Alt+S, Ctrl+Enter para partida, Tab/Shift+Tab e Esc; preservação de erro e idempotência |
| Arquivos e backup | Originais por empresa/ano/hash, backup consistente integral, restauração assistida em pasta nova e verificação de registros, valores e vínculos |
| Operações em massa | Limpar movimentos de todos os exercícios do módulo com uma confirmação; preservação dos protegidos, páginas até 5.000 e Excel da pesquisa completa |
| Contabilidade | Plano por empresa, centros de custo, saldos iniciais, múltiplas partidas balanceadas, modelos com vigência e estornos rastreáveis |
| Financeiro | Pagar/receber, parcelas, baixas parciais/totais com juros, multa e desconto; estorno de baixa e renegociação reversível |
| Conciliação | Vínculos individuais ou rateados; baixa somente mediante escolha explícita; consulta de títulos e pagamentos por participante |
| Exercícios e acessos | Doze meses por exercício/empresa/módulo; bloqueios independentes; grupos, concessões/bloqueios individuais, auditoria e permissões efetivas |
| Relatórios | Diário, Diário Consolidado por dia, Razão, Balancete, centros de custo, Balanço/DRE por classificação, fiscal, títulos, caixa e participantes; 17 modelos específicos com evidências e limites, prévia PDF maximizável, CSV/Excel/PDF |
| Parâmetros | CFOP, NCM, receitas, serviços, regras com vigência/versões e modelos reutilizáveis |
| Pré-apuração | Bases revisadas, regras versionadas por tributo, ajustes, memória de cálculo e identificação de alterações posteriores |
| Prosoft | Prévia/exportação contábil LC1/LC2 e CTA opcional; interface fiscal/contábil com escolha de tipos, mapeamentos versionados por empresa, trilha, totais e lote imutável |
| Competências | Fechamento fiscal e contábil independentes, com reabertura motivada |
| Acesso | Administrador, operador e consulta, com permissões por empresa |

As guias compartilham a empresa e preservam o exercício de cada módulo. **Fixar contexto / F8** permite escolher ou limpar a empresa, fixar um ano opcional e sugerir uma competência de 01 a 12. Sem ano fixado, permanece a seleção por empresa/módulo. A competência preenche início/fim nos relatórios e no Auditor, respeitando o último dia do mês; o intervalo continua editável e não muda as datas dos lançamentos. As preferências permanecem nesta aba do navegador e podem ser limpas. Limpar a empresa remove apenas a seleção da sessão, sem excluir dados. Editar outra empresa não a ativa. Modais preservam seu destino, e o servidor confere novamente contexto, propriedade dos registros e bloqueios dentro da transação.

**Visão geral** é a guia permanente e não tem botão de fechar. A faixa não mostra barras de rolagem: use as setas estreitas nas pontas, o gesto horizontal ou o teclado (←/→, Home/End e Enter). Delete fecha uma guia comum. Duplo clique em **Visão geral** ou Shift+Delete com ela em foco oferece fechar as demais guias, sempre com confirmação. Cancelar preserva as guias e rascunhos; confirmar descarta somente o estado ainda não salvo dessas telas, sem excluir registros já salvos.


## Parâmetros operacionais

Em **Empresas → Operação**, configure restrições opcionais e modelos reutilizáveis. Todas começam desligadas. O reenvio do mesmo original recupera lotes limpos sem duplicar movimentos. Limpar lote nunca exclui lançamentos. [Opções, recuperação e proteções técnicas](docs/PARAMETROS_OPERACIONAIS.md).

## API externa e eventos

A API externa oferece projeções de leitura de 37 recursos e eventos de 35 recursos, com webhooks assinados, WebSocket com cursor/ACK, credenciais revogáveis e permissões por empresa e domínio. Gestão e recuperação de entregas via API interna. A cobertura continua parcial: comandos externos, relatórios e conteúdos completos ainda têm lacunas. Consulte [matriz de domínios e contratos](docs/INTEGRATION_DOMAINS_V1.md) e [configuração do transporte](docs/INTEGRATION_API_V1.md).

## Limites que permanecem explícitos

- Regras tributárias da empresa começam vazias. A referência global de CFOP e suas alíquotas declaradas são informativas; importar um padrão cria rascunhos inativos. A simulação matemática não constitui apuração legal automática nem aprovação tributária.
- SPED corresponde ao perfil parcial documentado de EFD ICMS/IPI; não abrange todas as obrigações. Compactados são limitados por tamanho, quantidade, profundidade e codecs; arquivos criptografados ou multipartes são rejeitados. RAR comprimido depende de libarchive/bsdtar no Docker ou tar compatível do Windows. Transmissão de obrigações não está implementada.
- XML, bancos e leiautes reais exigem homologação. O código recuperado das referências não foi tratado como fonte original completa ou regra fiscal comprovada.
- O Razão possui modelo baseado no PDF fornecido, com comparação numérica e visual parcial. Os outros 16 modelos específicos são auxiliares, baseados nos campos e sem homologação visual Prosoft. [Cobertura, operação e lacunas](docs/RELATORIOS_E_MODELOS.md). ECD/ECF, livros legais, encerramento anual e consolidação entre empresas não estão implementados. Balanço/DRE exigem classificação explícita do plano; não presumem o encerramento do resultado.
- CTBLCTOS segue o PDF fornecido com LC1/LC2 e CTA opcional para contas movimentadas ausentes no destino. A nova API fiscal exporta parcialmente notas 55/65 já escrituradas em registros de entrada/saída de 2340/2611 posições; campos não cobertos ficam em branco com avisos. Plano 050 é o padrão de conferência, podendo ser escolhido outro plano e mapeamentos por empresa na chamada. A interface permite escolher entradas, saídas ou ambas e lançamentos com ou sem CTA, salvando mapeamentos separados por empresa/área. O [TRC PJ mínimo](docs/PROSOFT_TRC_PJ.md) é opcional para terceiros movimentados declarados ausentes; PF/livre, SLD e itens/faturas/demais registros fiscais permanecem pendentes. Não há homologação de importação no Prosoft nem escrita em sua base; não é geração de EFD oficial ou transmissão. [Contrato do exportador](docs/EXPORTACAO_PROSOFT_INCREMENTO.md) e [interface, inventário de layouts, testes e lacunas](docs/PROSOFT_INTERFACE_E_MAPEAMENTOS.md).
- Perfis são por empresa, sem permissões por campo. A restauração por empresa/exercício isolado permanece pendente. PostgreSQL está integrado ao Compose; backup e restauração seguem o backend da instalação e abrangem o banco integral e seus originais. Consulte o procedimento de PostgreSQL antes de migrar ou restaurar.
- Consultas dependem da cobertura e disponibilidade dos provedores. Ausência de IE não significa isenção. CNPJ alfanumérico é cadastrado manualmente; consulta externa numérica não certifica regime tributário.
- No perfil desktop SQLite, o banco deve permanecer em disco local, com uma instância gravadora por instalação. Bases Windows e Docker diferentes não se sincronizam automaticamente.

Detalhamento de origem, cobertura, decisões de persistência e pendências da etapa: [EVOLUCAO_0_7.md](docs/EVOLUCAO_0_7.md).

## Desenvolvimento e testes

Requisitos de construção: Python 3.12, Node.js 24 e npm. Qt é necessário somente para o desktop. As versões da interface e da API são derivadas dos manifests sincronizados pelo versionamento.

```bash
python -m pip install -r requirements-test.txt
npm --prefix frontend ci
npm --prefix frontend run build
python -m unittest discover -s tests -v
node --test frontend/tests/date-input.test.js
```

Para desenvolvimento pelo navegador, depois de compilar a interface:

```bash
python -m uvicorn app.api:app --host 127.0.0.1 --port 8765
```

`ESCRITURA_DATA_DIR` seleciona a pasta de dados. O modo normal começa vazio. `ESCRITURA_DEMO=1` habilita deliberadamente dados fictícios e deve usar outra pasta; não converta uma base demonstrativa em base operacional.

## Organização

| Caminho | Conteúdo |
|---|---|
| `app/` | API, domínio, banco, importadores e aplicativo gráfico |
| `frontend/` | Interface Vue, componentes, modais, estilos e testes de datas |
| `tests/` | Testes e fixtures sintéticas |
| `docker/` | Bases, imagens de infraestrutura e catálogo de fontes |
| `deploy/` | Compose e opções de ambiente para produção/desenvolvimento |
| `scripts/` | Construção, validação, empacotamento e automação de publicação |
| `.github/workflows/` | CI, release e manutenção de caches |
| `docs/` | Contratos, arquitetura, distribuição e validação |

[Operação 0.5](docs/OPERACAO_0_5.md) · [Diagnóstico e histórico](docs/DIAGNOSTICO_EXPANSAO_0_5.md) · [Matriz de rastreabilidade](docs/MATRIZ_RASTREABILIDADE.md) · [Validação 0.5](docs/VALIDACAO_0_5.md) · [Contrato da API](docs/API.md)

A [expansão 0.6](docs/EXPANSAO_0_6.md) documenta a precedência de permissões, a apuração revisada, a matriz de implementação/validação e as limitações concretas.

Os cenários e os limites dos testes estão em [VALIDACAO_0_6.md](docs/VALIDACAO_0_6.md).

### Cadastro e escrituração pelo assistente

O administrador pode pedir o cadastro de uma empresa, conferir código, razão social, CNPJ e regime e aprovar a proposta. No cartão da empresa, **Configurar certificado A1** abre o formulário protegido para o arquivo PFX/P12, a senha e os ambientes autorizados. O comprovante do cofre pode ser consultado pelo assistente.

Para escriturar o exercício, informe a empresa e o ano. A proposta percorre o acervo sincronizado e os documentos já importados da matriz e das filiais ativas da empresa. Quando o pedido informa o CNPJ de um estabelecimento, a seleção abrange apenas esse estabelecimento. Após a aprovação, o resultado mostra janeiro a dezembro, os documentos escriturados e as pendências de revisão. Meses vazios também aparecem.
