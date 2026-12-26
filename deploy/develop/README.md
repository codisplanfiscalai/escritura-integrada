# Implantação — develop

Use preferencialmente o ZIP de deploy de uma release: ele inclui `.env` preenchido com tags publicadas. Para trabalhar a partir deste diretório, copie `.env.example` para `.env`; ele acompanha a tag móvel `:develop` da pré-release.

**Stack já instalada com volumes nomeados:** siga a [migração de armazenamento](../../docs/DOCKER_STORAGE.md) antes de trocar mounts. Pastas vazias não recebem os dados dos volumes antigos automaticamente.

Se já usa `./data/app:/data`, preserve esse mount e seu Compose atual, sem init ou nova cópia do volume guardado. Veja a rota de bind existente na documentação e o override explícito `deploy/compose.existing-bind.yaml` (no ZIP, ao lado do Compose).

No Dockge, mantenha o nome do projeto, a senha do PostgreSQL e os mounts da stack existente. Em instalação nova, os valores padrão usam volumes nomeados para a aplicação, o PostgreSQL e o cofre. O primeiro deploy requer somente `compose.yaml` e `.env`. Se optar por bind mounts, prepare e confira os diretórios antes de subir a stack.

```sh
docker compose up -d
docker compose ps
```

O app usa `pull_policy: always`: pull/up consulta o registro mesmo com imagem em cache, inclusive ao usar `:develop` (pré-release) ou `:latest` (main estável). Produção mantém uma tag versionada por padrão. Em stacks antigas, incorpore `services.app.pull_policy: always` no Compose usado pela stack, preservando `.env`, projeto e volumes. Código/ZIP novo não atualiza a stack instalada. No Dockge, salve a alteração e execute atualizar/implantar com pull/up; reiniciar o container não basta. Não há atualização contínua automática. O override `compose.release.yaml` mantém as imagens fixadas e a política para offline/rollback.

O Assistant Core também usa `pull_policy: always`. Sua imagem fica no `.env`:

```dotenv
ASSISTANT_CORE_IMAGE=ghcr.io/wkarts/argws-assistant-core:latest
```

Em uma stack antiga, troque o digest literal de `services.assistant-core.image` por `${ASSISTANT_CORE_IMAGE:-ghcr.io/wkarts/argws-assistant-core:latest}`. Depois, versões ou digests específicos são selecionados somente no `.env`. O pacote offline mantém `compose.offline.yaml` com imagem versionada e `pull_policy: never`.

Somente a aplicação publica uma porta, em `127.0.0.1:8001`. O primeiro acesso solicita a criação do administrador. Produção e desenvolvimento usam projetos e diretórios de dados separados.

PostgreSQL é obrigatório e inicia com a aplicação. Redis, MySQL e MinIO são perfis opcionais. Em um schema vazio, a aplicação inicializa o banco no primeiro deploy. Para recuperar SQLite ou um backup anterior, mantenha os volumes e siga o [procedimento de migração e conferência](../../docs/POSTGRES_OPERACIONAL.md).
