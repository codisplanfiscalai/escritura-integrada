# PostgreSQL operacional — validação em PR draft

Esta implementação usa tabelas relacionais PostgreSQL reais para autenticação,
escrituração, relatórios, originais, eventos e dados do cofre. Não usa staging JSONB
como banco do aplicativo. Não foi executada migração de cliente nem implantação.
A homologação desta branch não autoriza produção.

## Contrato de execução

O Compose padrão exige PostgreSQL 17+, senha no `.env` e banco saudável. Somente a
porta da aplicação é publicada. Não há fallback SQLite se a conexão, schema ou
histórico falhar. Desktop mantém SQLite por padrão; `ESCRITURA_DATABASE_BACKEND`
aceita apenas `sqlite` ou `postgresql`. A URL isolada não seleciona backend.

O operador precisa apenas de `compose.yaml`, `.env` e armazenamento persistente.
Os comandos abaixo já estão dentro da imagem, sem script externo ou arquivo SQL
no host. Use uma imagem construída desta branch para os testes; imagens antigas
não contêm estes comandos. O `.env` exige `ESCRITURA_IMAGE`, `POSTGRES_PASSWORD`
(senha longa, mínimo 16 caracteres na imagem PostgreSQL do projeto), e pode
configurar `POSTGRES_USER`, `POSTGRES_DB`, `ESCRITURA_DATABASE_SCHEMA`.

Mantenha o mesmo `COMPOSE_PROJECT_NAME` e `ESCRITURA_APP_DATA_BIND` de instalações
existentes. O bind existente não deve ser trocado pelo volume vazio. Quando não
informados, instalações novas usam os volumes `app_data` e `postgres_data`.
`ESCRITURA_POSTGRES_DATA_BIND` permite um diretório PostgreSQL persistente explícito.
Diretórios bind devem existir com permissões corretas para a imagem; não use um
diretório de outro banco. Nunca execute `down -v` para atualizar.

## Instalação nova, sem SQLite anterior

```sh
docker compose up -d
```

O app inicializa um schema PostgreSQL vazio no primeiro deploy e protege a origem se encontrar SQLite anterior. Reinícios validam o histórico/checksum; não recriam nem esvaziam tabelas.
Nenhuma sessão ou empresa de demonstração é criada por padrão.

## Primeiro deploy no Dockge com dados anteriores

Mantenha os volumes e o nome do projeto. Pare os escritores da origem SQLite. Para migrar no primeiro boot de um PostgreSQL vazio, indique no `.env` a origem montada, por exemplo `ESCRITURA_MIGRATION_SOURCE=/data/escritura.sqlite3` ou `/data/backup.zip`. O ZIP deve ser o backup SQLite do Escritura com manifesto. Para `.eibk`, monte o chaveiro original fora de `/data` e configure `ESCRITURA_BACKUP_KEYRING_DIR` no ambiente do serviço. A chave de backup e o volume do cofre A1 são distintos. Após conferir a migração, deixe a opção de origem vazia. Em um Compose anterior, acrescente `ESCRITURA_MIGRATION_SOURCE: ${ESCRITURA_MIGRATION_SOURCE:-}` em `services.app.environment`.

Se o destino já estiver inicializado, recupere pelo painel de backups para um schema isolado ou use o comando abaixo com uma cópia montada. Funciona mesmo com o app parado, desde que o PostgreSQL esteja saudável.

```sh
docker compose run --rm --no-deps app python -m app.postgres_transfer migrate-sqlite --source /data/backup.zip --new-schema --acknowledge-stopped-sqlite
```

Para um pacote com checksum externo, acrescente `--sha256 HASH`. Confira os totais e o schema `restore_…` devolvido. Para ativá-lo após a conferência, ajuste `ESCRITURA_DATABASE_SCHEMA` no `.env` e recrie o app mantendo os volumes. O banco atual continua disponível no schema anterior.

## Migração explícita de SQLite

Faça primeiro uma cópia de segurança independente do diretório e do COFRE A1.
Pare todos os processos que escrevem nesse SQLite, inclusive desktop, automações
e contêineres antigos. O aplicativo não consegue provar que um processo externo
foi parado; a confirmação abaixo declara essa condição necessária. Escritas
SQLite posteriores ao snapshot não serão transferidas.

```sh
docker compose stop app
docker compose up -d postgres
docker compose run --rm --no-deps app python -m app.postgres_transfer migrate-sqlite --source /data/escritura.sqlite3 --acknowledge-stopped-sqlite
docker compose up -d app
```

O PostgreSQL de destino deve estar vazio: não execute `initialize` antes de
`migrate-sqlite`. Uma segunda importação é recusada, mesmo se aparentemente igual.
O comando usa a API de backup SQLite, incluindo commits no WAL, e atualiza apenas
uma cópia temporária quando necessário. Não reescreve, apaga ou muda journal mode
na origem. Todas as tabelas/colunas conhecidas são transferidas com parâmetros,
IDs, relações, centavos inteiros, blobs, eventos, tombstones e reservas de IDs.
Contagens e hashes de todas as linhas são reconciliados antes do commit.
Gatilhos de integração não reemitem eventos históricos durante a cópia.
DDL, importação, restrições e reinício de sequências são transacionais: falha
impede o commit. Não há mescla nem recuperação automática de uma tentativa incerta;
confira o histórico do destino antes de qualquer nova tentativa.

Preserve a cópia SQLite. Depois de novas gravações PostgreSQL, voltar a ela perde
essas gravações: não existe rollback automático seguro. Uma reversão exige um
plano explícito de reconciliação e parada de escritores.

## Backup e restauração de prova

O painel de backups seleciona o adaptador PostgreSQL operacional e mantém o
encapsulamento AES-GCM e as chaves externas existentes. A verificação restaura
em um schema aleatório, reconcilia todas as linhas e remove somente esse schema
de prova. A restauração manual do painel deixa um schema novo e recibo local;
nunca ativa nem sobrescreve o schema operacional.

Para uma exportação administrativa local (ZIP **não cifrado**, arquivo privado):

```sh
docker compose exec app python -m app.postgres_transfer backup --output /data/backup-pg.zip
docker compose exec app python -m app.postgres_transfer restore --source /data/backup-pg.zip
```

O destino do arquivo deve ser novo. O backup usa snapshot REPEATABLE READ e trava
os escritores do aplicativo durante a captura, inclui originais e reservas de
sequências, e limita o conteúdo lógico a 512 MiB. Para bancos maiores, esta versão
recusa a operação; não trunca. Não altere o banco por ferramentas externas durante
migração/backup. A restauração é atômica em `restore_<identificador aleatório>`;
o papel de banco precisa de permissão CREATE SCHEMA. O resultado informa o schema.
Sessões são invalidadas após a conferência integral. A ativação exige parada,
revisão do recibo, escolha explícita de `ESCRITURA_DATABASE_SCHEMA` e reinício.
Não restaure um ZIP SQLite como backup PostgreSQL; use a migração explícita.

COFRE A1: o ciphertext por empresa em `operations` é preservado; a chave continua
fora do banco, no mesmo volume privado `reception_vault`. Copie/recupere essa chave
separadamente conforme COFRE_A1.md. Sem a chave original, o backup do banco não
recupera o A1. Não exporte certificados, chaves ou dados reais para Git/CI.

## Retorno a SQLite depois do corte: bloqueio técnico

Não há conversor PostgreSQL → SQLite nesta versão. O SQLite preservado contém
somente o estado anterior ao corte. Um lançamento novo, uma alteração ou exclusão
no PostgreSQL não aparece nele. Trocar a variável de backend, copiar esse arquivo
ou importar um CSV financeiro não reconcilia o banco inteiro.

O marcador `_escritura_import` identifica a importação; não é um log reversível.
Os eventos de integração também não constituem CDC completo de todas as tabelas.
Uma reconciliação teria de construir **outro SQLite**, com versão de schema
compatível, e preservar todas as tabelas, tipos, blobs, IDs, relações, tombstones,
reservas em `sqlite_sequence`, auditoria e chave externa do cofre; depois comparar
contagens, hashes e saldos por empresa, invalidar sessões e testar os relatórios.
Esse conversor e essa homologação **não estão implementados**. Portanto, retorno
para SQLite após gravações PostgreSQL está bloqueado, sem promessa de rollback.

A recuperação disponível preserva as novas gravações **continuando em PostgreSQL**:
parar todos os escritores, capturar o banco atual, restaurar em destino novo e
conferir antes de decidir qualquer ativação. O ensaio sintético
`scripts/probes/postgres_recovery.py` migra uma origem SQLite, grava um lançamento
de R$ 123,45 somente no PostgreSQL e demonstra que a origem não o contém; o dump
nativo restaurado preserva esse lançamento e os demais dados. Não executa retorno
para SQLite nem ativa o destino.

## Bases maiores que 512 MiB: recuperação nativa PostgreSQL

O teto do adaptador da aplicação mede os **JSONL tipados descompactados**, não o
arquivo ZIP nem `pg_database_size`. Blobs são codificados em base64: podem consumir
aproximadamente 4/3 do tamanho original, além de metadados. Assim, um banco menor
que 512 MiB pode exceder o teto. A captura recusa o excesso; um arquivo parcial sem
manifesto não é backup válido e a restauração o rejeita. Não aumente apenas a
constante: limites de envelope cifrado, memória, disco, tempo e restauração também
precisariam de homologação. A interface de backups mantém esse limite.

Alternativa administrativa: os utilitários `pg_dump` e `pg_restore` já estão na
imagem PostgreSQL. O formato custom não herda o teto de 512 MiB do aplicativo.
O procedimento abaixo usa somente Compose, o armazenamento e ferramentas presentes
na imagem. Pare também escritores externos e outras instâncias da aplicação;
a parada mantém as reservas de sequências alinhadas ao snapshot. Execute em shell
com erro fatal, confira o espaço disponível e não use `--clean` ou `--create`.

Captura (o nome novo e `noclobber` evitam substituir arquivo existente):

```sh
(
  set -eu
  umask 077
  mkdir -p ./backups
  backup="./backups/postgres-$(date -u +%Y%m%dT%H%M%SZ)-$$.dump"
  set -C
  docker compose stop app
  docker compose exec -T postgres sh -ceu 'exec pg_dump --format=custom --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"' > "$backup"
  sha256sum "$backup" > "$backup.sha256"
  printf 'Dump concluído: %s\n' "$backup"
)
```

Somente considere a captura completa se o comando terminar com sucesso e o hash
for produzido. Falha deixa o app parado e pode deixar arquivo parcial; confira
antes de repetir com nome novo. A retomada do app original é uma decisão explícita.
O arquivo custom é **comprimido, não cifrado**; 0600 não substitui criptografia.
Para uso operacional, guarde-o em armazenamento cifrado com cópia independente;
a UI não oferece cifragem/restauração desse formato. Chave A1 e outros arquivos
externos exigem sua cópia separada.

Restauração de prova (substitua somente o caminho do backup):

```sh
(
  set -eu
  backup='./backups/ARQUIVO-CONFERIDO.dump'
  sha256sum -c "$backup.sha256"
  destino="restore_test_$(date -u +%Y%m%d%H%M%S)_$$"
  docker compose exec -T postgres sh -ceu 'exec createdb --username="$POSTGRES_USER" --template=template0 "$1"' sh "$destino"
  docker compose exec -T postgres sh -ceu 'exec pg_restore --username="$POSTGRES_USER" --dbname="$1" --single-transaction --exit-on-error --no-owner' sh "$destino" < "$backup"
  printf 'Banco novo, não ativado: %s\n' "$destino"
)
```

Se `createdb` falhar, pare: não adote banco existente. Falha de restauração reverte
a transação; o banco novo vazio permanece para diagnóstico. Não altere
`POSTGRES_DB` para esse banco antes da conferência. Diferentemente do adaptador da
aplicação, a restauração nativa conserva sessões: devem ser invalidadas no destino
antes de uma ativação futura. Papéis/tablespaces globais não fazem parte desse dump;
as permissões e dependências exigem conferência em outro cluster. Use ferramentas
da mesma versão principal do servidor. O papel precisa poder criar banco; se não
puder, a criação exige o administrador, sem ampliar permissões automaticamente.

O ensaio obrigatório na CI usa 513 MiB reais de blobs sintéticos compressíveis:
confirma a recusa do adaptador limitado, executa dump/restore nativos e reconcilia
as 86 tabelas (blobs por SHA-256), valores financeiros, empresas, sequências e
marcador de importação. Isso valida correção funcional, **não** prazo de recuperação,
compressão de dados reais ou desempenho em bancos muito maiores. Backup físico
com WAL/PITR é outra opção de infraestrutura; não foi implementado nem homologado
por esta PR. O dump local no mesmo host, sozinho, não cobre perda desse host.

Referências oficiais: [pg_dump 17](https://www.postgresql.org/docs/17/app-pgdump.html)
e [pg_restore 17](https://www.postgresql.org/docs/17/app-pgrestore.html).

## Desenvolvimento e evidência

`app/data/postgres/001.sql` e `002_triggers.sql` são SQL nativo versionado. O
manifesto `source.json` contém a estrutura e os catálogos públicos de referência,
nunca dados de clientes. Novas alterações após publicação exigem nova migração;
não edite um checksum já aplicado. A camada de conexão só reconhece placeholders
fora de literais e comentários, não traduz dialetos por substituição de texto.
Consultas específicas possuem alternativas explícitas, com parâmetros separados.

Os escritores usam trava transacional para manter o contrato anterior de
numeração, idempotência e revalidação do contexto da sessão. Isso prioriza
compatibilidade; não promete escalabilidade de múltiplos escritores simultâneos.
O diretório `backup-control` ainda usa SQLite somente para a fila local de backups,
nunca como fallback ou banco fiscal/contábil.

A CI executa `tests/test_postgres_operational.py` com servidor real e schemas
sintéticos descartáveis, além dos ensaios preparatórios e da suíte agregada.
Consulte os resultados do SHA da PR: ausência de resultado, falha ou skip não é
homologação. Sem merge, deploy ou migração de dados reais nesta tarefa.

## Preparação automática dos diretórios do app

O Compose inicia `app-data-init` antes de liberar o serviço `app`. O preparador
usa a mesma imagem e o mesmo volume `/data`, cria `backup-control`, `work` e
`restores` quando ausentes e ajusta o proprietário para `10001:10001`.
Diretórios privados usam `0700`; arquivos da fila de backups usam `0600`.
Os bytes e o histórico existente são preservados. Links e arquivos especiais
na fila são recusados, e o preparador não percorre o restante do acervo do app.

O preparador é um contêiner temporário sem rede, porta, senha PostgreSQL ou
acesso aos volumes do cofre A1, PostgreSQL e MinIO. A API continua executando
como `10001:10001`. Se a preparação falhar, o Compose bloqueia a subida do app
e mostra o erro em `docker compose logs app-data-init`.

Para receber essa automação, atualize tanto a imagem quanto o `compose.yaml`
da release e preserve os valores do `.env` e o volume existente. Na próxima
execução de `docker compose up -d`, a preparação ocorre automaticamente.

## Arquivos por empresa no MinIO

Na stack que usará armazenamento de objetos, habilite o perfil `minio` em `COMPOSE_PROFILES`. Preserve os perfis já ativos e o diretório persistente de MinIO configurado no Compose. No serviço app, configure `ESCRITURA_MINIO_ENDPOINT=http://minio:9000` para a rede interna, `ESCRITURA_MINIO_BUCKET=escritura-arquivos`, `ESCRITURA_MINIO_ACCESS_KEY` e `ESCRITURA_MINIO_SECRET_KEY`. Para um serviço externo use HTTPS. Use um bucket exclusivo por instalação e uma credencial com acesso a seus objetos. O par `MINIO_ROOT_USER` e `MINIO_ROOT_PASSWORD` configura o servidor, e pode ser diferente da credencial do app. Para um bucket provisionado externamente, `ESCRITURA_MINIO_CREATE_BUCKET=0` evita a tentativa de criação; a credencial do app deve poder consultar o bucket e operar seus objetos.

`docker compose up -d` cria e prepara o diretório do MinIO, espera a saúde dos serviços e cria o bucket se necessário. Antes de liberar a API, o app verifica os arquivos ativos do schema PostgreSQL selecionado. Se já houver um dump restaurado, indique o nome devolvido pelo restore em `ESCRITURA_DATABASE_SCHEMA` no `.env`. O log do app mostra a quantidade e o total de bytes verificados. Reinícios normais verificam a disponibilidade do bucket sem repetir a cópia. Uma verificação interrompida é retomada na próxima subida; um objeto divergente impede a abertura da API.

Para uma conferência adicional sem ativar outro schema, defina `SCHEMA_RECUPERADO` e use o comando administrativo:

```sh
docker compose run --rm --no-deps -e ESCRITURA_DATABASE_SCHEMA="${SCHEMA_RECUPERADO:?informe o schema restaurado}" app python -m app.object_store --create-bucket
```

Em bucket já provisionado, omita `--create-bucket`. O resultado informa a quantidade e os bytes relidos do MinIO. O envio pode ser retomado. Cada objeto tem chave `companies/<empresa>/<ano>/<categoria>/<sha256>`. Um objeto presente com hash divergente interrompe a operação. Com o endpoint habilitado, o serviço de arquivos grava e lê objetos do MinIO. Os blobs permanecem no PostgreSQL para o backup integral e a reconstrução de objetos ausentes. O cofre A1 e o controle local de backups têm armazenamento próprio.

## Gerenciador PostgreSQL

Use em `POSTGRES_USER` o nome do papel que já existe no volume PostgreSQL. O
valor pode ser `escritura`, `postgres` ou outro nome escolhido na primeira
inicialização. Em um volume existente, editar `POSTGRES_USER` ou
`POSTGRES_PASSWORD` altera a configuração dos contêineres. Para alterar o papel
ou a senha no banco, faça a operação pelo PostgreSQL e sincronize o `.env`.

Abra **Ferramentas → Bases de dados** dentro do Escritura com a sessão do administrador.
O servidor usa a conexão PostgreSQL operacional nas ações do catálogo. Se a conexão
operacional for de superusuário, o servidor prepara automaticamente contas PostgreSQL
internas para o editor e a restauração. O nome em `POSTGRES_USER` é usado como está,
inclusive quando se chama `escritura`. Instalações com regras próprias de privilégios podem
definir `ESCRITURA_POSTGRES_MANAGER_USER` e `ESCRITURA_POSTGRES_MANAGER_PASSWORD` no servidor.

Em **Sistema → Usuários e acessos**, cada ferramenta pode ficar oculta ou
permitir consulta geral, por empresa ou por nomes de recursos selecionados.
O vínculo de cada base ou bucket dedicado com uma empresa fica no seu
respectivo gerenciador. As operações de alteração, administração do servidor
e uso do editor SQL são reservadas aos administradores do Escritura.

Um administrador do PostgreSQL pode preparar um login de consulta no psql.
Ajuste o nome do banco, do schema e das tabelas conforme a instalação.

```sql
CREATE ROLE escritura_operador LOGIN;
\password escritura_operador
GRANT CONNECT ON DATABASE escritura TO escritura_operador;
\connect escritura
GRANT USAGE ON SCHEMA public TO escritura_operador;
GRANT SELECT ON public.companies TO escritura_operador;
```

Conceda CREATEDB ao operador que gerenciar bases próprias. Para administrar
objetos em bases existentes, conceda os privilégios de forma explícita. Os logins
com superusuário, replicação ou acesso aos arquivos e comandos do servidor ficam
fora do editor SQL. A conta automática do editor recebe privilégios sobre tabelas
e sequências do schema selecionado. Pode criar objetos em schemas auxiliares
e respeita as políticas de acesso a linhas do banco. Alterações na estrutura de
objetos existentes exigem os privilégios PostgreSQL correspondentes. O catálogo
usa as permissões da conexão operacional e preserva a base ativa nas ações de renomear e excluir.

A grade permite abrir tabelas, inspecionar índices e restrições, inserir registros
e exportar as linhas exibidas em CSV. Tabelas com chave primária permitem editar
e excluir registros com conferência da versão da linha. O editor executa uma
instrução por vez e oferece os modos
**Somente leitura**, **Gravação em transação** e **Manutenção (autocommit)**,
adequado para comandos como VACUUM. Use Ctrl+Enter ou ⌘+Enter para executar
a seleção do editor. A auditoria registra o operador, o login PostgreSQL, o
destino, o resultado e a impressão digital de instruções de gravação e manutenção.
Cada base pode ter guias SQL independentes na sessão, com instrução, modo e
resultado próprios. O catálogo permite criar e renomear schemas, além de
renomear tabelas, visões e sequências. Excluir pelo catálogo exige confirmação
e respeita dependências. O schema operacional fica protegido nessas ações.
Em **Dados**, exporte uma tabela inteira ou importe CSV em uma única transação.
Use UTF-8, vírgula como separador e o mesmo cabeçalho do CSV exportado. A
transferência comporta até 128 MiB.

A aba **Backup e restauração** exporta a base escolhida em formato nativo
`.dump` e importa arquivos desse formato de até 1 GiB em uma nova base.
A restauração usa um papel com `CREATEDB` e sem associação a outros papéis.
O Escritura provisiona um papel separado automaticamente quando a conexão operacional
usa um superusuário. Use um dump de origem confiável. A imagem Docker inclui
`pg_dump` e `pg_restore` da mesma linha do PostgreSQL empacotado.

Prepare tabelas auxiliares em schema próprio ou em outra base. O schema
operacional do Escritura é validado no início do aplicativo e segue o histórico
de migrações. Operações SQL administrativas executam diretamente no PostgreSQL.
Os lançamentos de rotina continuam nas telas do Escritura.

O painel administra as bases visíveis no servidor. O vínculo entre empresa e
conexão operacional do ERP continua no banco central. **Backups remotos** gerencia
a cópia do ambiente operacional.

## Gerenciador MinIO

Abra **Ferramentas → Buckets MinIO** com uma conta administradora do Escritura.
O painel usa o endpoint definido em `ESCRITURA_MINIO_ENDPOINT` e as chaves
do servidor. Para uma identidade administrativa separada, preencha
`ESCRITURA_MINIO_MANAGER_ACCESS_KEY` e `ESCRITURA_MINIO_MANAGER_SECRET_KEY`;
quando ambas estiverem vazias, são usadas as chaves operacionais já configuradas.

Use o catálogo para criar buckets, navegar por prefixos, consultar detalhes,
enviar até 100 arquivos por vez e baixar objetos. Cada upload comporta 512 MiB,
sujeito aos limites do proxy da instalação. O envio preserva chaves existentes.
A seleção na lista permite excluir objetos do bucket em lote. A exclusão de bucket exige que o MinIO o
reconheça como vazio, incluindo versões e marcadores de exclusão. O histórico
registra as alterações administrativas.
Use **Copiar** para duplicar um objeto de até 24 MiB no mesmo bucket ou em
outro bucket, com a chave de destino escolhida.

A aba **Versionamento** permite consultar, ativar ou suspender o versionamento
de buckets auxiliares. A consulta por chave completa permite acessar versões
anteriores e baixar uma versão específica. A remoção de um marcador de exclusão
pode tornar a versão anterior novamente visível.

Em **Transferências**, exporte os objetos atuais do bucket ou do prefixo em ZIP
e importe arquivos em uma pasta escolhida. A importação preserva chaves existentes
e informa quantas foram gravadas. Cada ZIP comporta 2.000 entradas, 512 MiB
no conjunto e 24 MiB por objeto. Inclua as versões históricas e as configurações
do bucket nos procedimentos de recuperação da infraestrutura quando forem necessárias.

Administradores podem operar também o bucket `ESCRITURA_MINIO_BUCKET`, conforme as
permissões da chave S3. As operações de exclusão solicitam confirmação. O escopo
por empresa tem acesso aos buckets dedicados vinculados a ela.

### Seleção das ferramentas de administração

| Configuração ativa | Ferramenta |
|---|---|
| PostgreSQL | Gerenciador integrado com catálogo, dados, SQL, backup e restauração |
| SQLite | Administração SQLite com catálogo, dados, SQL, integridade e backup |
| MinIO | Estado, identidades e políticas, com navegação de buckets em sua própria guia |
| Armazenamento local | Arquivos por empresa e pasta administrativa para arquivos avulsos |

O menu segue a configuração real de banco e armazenamento. No MinIO, métricas do servidor e operações sobre identidades exigem que a credencial tenha as permissões correspondentes. Para separar a administração do acesso de arquivos, configure `ESCRITURA_MINIO_MANAGER_ACCESS_KEY` e `ESCRITURA_MINIO_MANAGER_SECRET_KEY`. No armazenamento local, os originais seguem a integridade da aplicação e a pasta administrativa aceita arquivos e subpastas independentes.

A imagem Docker já inclui o MinIO Client. Em uma instalação com MinIO fora do Docker, `ESCRITURA_MINIO_ADMIN_CLIENT` pode apontar para o caminho absoluto do executável oficial.

### Interfaces de administração de código aberto

O administrador abre as interfaces pelo menu **Ferramentas**. São páginas próprias no domínio do Escritura, na mesma aba, com um botão de retorno. A sessão de administrador é verificada para cada requisição às ferramentas.

- **Ferramentas → pgAdmin 4** abre a interface oficial na mesma aba e no domínio do Escritura, sem iframe. A sessão do administrador dá acesso ao pgAdmin. Abra **Servers → Escritura → PostgreSQL do Escritura** para conectar com a senha do PostgreSQL. A árvore de objetos, o Query Tool e as operações de backup e restauração pertencem ao próprio pgAdmin.
- **MinIO** abre o OpenS3 Console, com gestão de buckets, objetos, identidades e políticas. O Escritura usa as credenciais MinIO configuradas no servidor para iniciar a sessão. Se o MinIO recusar a autenticação automática, o console abre sua tela de acesso.
- **SQLite** abre o sqlite-web no aplicativo, inclusive no desktop. A ferramenta consulta a base operacional e permite baixar uma cópia. A base ativa é aberta em modo somente leitura.

O `compose.yaml` padrão inclui o pgAdmin e inicia o OpenS3 quando o perfil `minio` ou `opens3` está ativo. As duas imagens são distribuídas pelo GHCR da Codisplan e no pacote offline carregado com `docker load`. Para atualizar a stack no Dockge, use o Compose do ambiente correspondente, preserve o `.env` e os volumes existentes e clique em **Atualizar**. O pgAdmin guarda sua configuração no volume `pgadmin_data`. Os dois consoles são acessados pela porta do Escritura.

As imagens de suporte têm a tag `latest`, atualizada após a validação das imagens no workflow de release. Os exemplos de `.env` usam `latest` para Redis, PostgreSQL, MySQL, MinIO, pgAdmin e OpenS3. O pacote de implantação usa as tags fixas da sua publicação e informa os digests em `images.json` para instalações reproduzíveis e offline.

Em uma instalação que ainda usa o Compose anterior, inicie o pgAdmin com o arquivo complementar da release que já contém a integração.

```sh
docker compose -f compose.yaml -f compose.ferramentas.yaml up -d pgadmin
```

Para o MinIO da própria stack, use `COMPOSE_PROFILES=minio` no `.env`. Para um MinIO externo já configurado no Escritura, use `COMPOSE_PROFILES=opens3`. Os consoles usam portas internas no loopback da aplicação. O proxy HTTPS externo deve preservar o cabeçalho `Host` e encaminhar as requisições ao Escritura, inclusive upgrades WebSocket.

Projetos usados: [pgAdmin 4](https://www.pgadmin.org/), [OpenS3 Console](https://github.com/opens3/console) e [sqlite-web](https://github.com/coleifer/sqlite-web).
