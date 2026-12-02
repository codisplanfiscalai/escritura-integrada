> O padrão desta revisão é o [Core integrado no pacote](assistant/ENTREGA.md). A configuração abaixo documenta exclusivamente a compatibilidade v1 para instalações que optaram pelo serviço separado.

# Assistente fiscal · Core 0.2

O painel usa a sessão do Escritura, a empresa e a competência ativas. Aparece no módulo Fiscal após habilitação no servidor e com permissão de leitura de importações. O navegador acessa somente o Escritura. Credenciais, autorização do Core e regras fiscais permanecem no backend.

## Recursos entregues

| Ação | Resultado e limites |
|---|---|
| Consultar pendências de XML | Conta resumos sem XML integral e versões divergentes no acervo DF-e/NF-e da matriz. Eventos não são documentos a escriturar. |
| Prévia para revisar a escrituração | Conta XMLs classificados ainda não localizados no cadastro fiscal, sem gravar documentos. Exige leitura/importação e permissão de escrituração. |
| Escriturar documentos conferidos | Seleciona até 100 documentos já conferidos da competência ativa; apresenta a prévia nativa e exige observação e confirmação explícita. |
| Orientações | Perguntas operacionais predefinidas, respondidas pelo conhecimento aprovado do Core com identificação da fonte. Nenhum dado fiscal é enviado. |

As duas consultas de acervo usam mês de emissão, ambiente padrão e metadados classificados de até 100 recibos, com aviso de resultado parcial. Não cobrem automaticamente NFSe/ADN, filial, NFStock, material legado, manifestação ou consultas à SEFAZ. Zero nesse recorte não significa ausência de outras pendências.

A escrituração atua no cadastro fiscal nativo, com as validações de cada documento, inclusive de serviços quando presentes nesse cadastro. Reutiliza `BulkOperations` e `_book_document`: bloqueios de competência, dependências, permissões, auditoria e transação continuam pertencendo ao Escritura. Não importa XML, transmite documento, paga título ou gera integração contábil automaticamente.

## Confirmação

1. **Escriturar documentos conferidos** → selecionar documentos → **Avançar para conferência**.
2. Conferir empresa, competência, documentos, avisos e bloqueios; informar a observação.
3. **Confirmar escrituração** solicita nova autorização ao Core e revalida sessão, perfil, empresa, competência e ACL local dentro da transação.
4. A prévia persiste por 15 minutos e seu hash cobre dados/dependências. Alterações exigem nova conferência. Repetir a mesma confirmação devolve o resultado gravado sem duplicar a escrituração.
5. **Cancelar** invalida uma prévia pendente da mesma sessão, inclusive se o Core estiver indisponível. Fechar o painel não confirma nada; trocar o contexto descarta os dados da tela. Uma operação concluída não é cancelada por esse botão.

## Provisionamento

Usar Core 0.2 da [PR do núcleo](https://github.com/wkarts/ARGWS-Assistant-CORE/pull/2), ou versão posterior compatível, com `CORE_STATE_FILE` em volume persistente. Escrita é recusada sem esse estado. Parâmetros do backend Escritura, fora do Git:

| Parâmetro | Uso |
|---|---|
| `ESCRITURA_ASSISTANT_ENABLED` | `1` habilita; padrão desligado. |
| `ESCRITURA_ASSISTANT_URL` | Origem HTTPS aprovada, sem usuário/senha/caminho/query, ou exatamente `http://core:8000` em rede privada isolada. |
| `ESCRITURA_ASSISTANT_SECRET` | Segredo exclusivo aleatório de pelo menos 32 bytes. |
| `ESCRITURA_ASSISTANT_INSTALLATION` | Identificador estável não sensível: minúsculas, números e hífen, 2–48 caracteres. |
| `ESCRITURA_ASSISTANT_KEY_ID` | Para Core central com várias instalações, igual ao identificador da instalação. Omitir mantém compatibilidade com a política legada de chave única. |

Usar apenas um overlay: [remoto](../deploy/compose.assistant-remote.example.yaml) ou [privado](../deploy/compose.assistant-private.example.yaml). O privado não publica porta. Configurar imagem aprovada, estado persistente gravável pelo UID 10001 e política privada do Core; validar Compose com `config --quiet`, sem imprimir segredos. O Compose base permanece independente do assistente.

Exemplo da política do Core para instalação `escritorio-a`, empresa 1 e perfil `admin`:

```json
{"escriture":{"installations":{"escritorio-a":{"secret_env":"CORE_HOST_ESCRITORIO_A_SECRET","tenants":{"escritorio-a:1":{"admin":["catalog","knowledge","action:xml_pending","action:bookkeeping_preview","action:book_document"]}}}}}}
```

O segredo referenciado é o mesmo cadastrado no Escritura. Cadastrar perfis/empresas reais explicitamente; não há concessão por curinga. Cada instalação possui sua chave e prefixo. Concessões do Core nunca substituem a ACL fiscal.

## Fronteiras e contrato

Host → Core: `GET /v1/contracts`, `POST /v1/authorizations/escriture/{ação}` com corpo vazio e `POST /v1/knowledge/escriture/answer` com pergunta genérica fixa. Bearer HS256, emissor/audiência, instalação+IDs, perfil, escopo específico, validade de 45 segundos e UUID de uso único. Sem nomes, CNPJ, NSU, chaves, XML, valores ou contagens fiscais no Core.

Rotas locais: `/api/companies/{cid}/assistant/v1/catalog`, `/actions/{ação}`, `/knowledge/{tópico}`, `/bookable-documents` e `/operations/book-document/{preview,confirm,cancel}`. Cookie/CSRF e header `X-Assistant-Period` usam a sessão nativa; respostas não são armazenadas em cache. O Core publica contratos e autoriza; os efeitos acontecem no host. Novas ações exigem adaptador e executor local explícitos.

O transporte não segue redirecionamentos nem proxies herdados; limita tempo, tamanho e tipo da resposta. Falhas de configuração ou autorização bloqueiam a operação, preservando os menus fiscais nativos.

## Verificação e desativação

```sh
PYTHONPATH=.:tests python -m unittest tests.test_assistant_core tests.test_assistant_operations
PYTHONPATH=.:tests python scripts/qa_assistant_core.py /caminho/assistant-core
```

A segunda prova inicia Core e Escritura reais sobre dados descartáveis e cobre TLS sintético, DNS privado emulado, escrituração confirmada e repetição. Com frontend compilado e `ESCRITURA_ASSISTANT_TEST_CHROMIUM` apontando ao Chromium instalado, verifica seleção, prévia e confirmação no navegador móvel. `ASSISTANT_TEST_CORE_PYTHON` permite runtime de teste separado. Essas opções pertencem aos scripts de teste.

A CI fixa o SHA do Core, executa navegador e testes em PostgreSQL. Testes não acessam bancos reais, serviços fiscais ou credenciais de produção.

Para desativar, ajustar `ESCRITURA_ASSISTANT_ENABLED=0`, reiniciar o Escritura e revogar a instalação no Core. Não há migration nova no Escritura: reutiliza-se a tabela existente de prévias em lote. Registros e auditoria de operações concluídas permanecem disponíveis.
