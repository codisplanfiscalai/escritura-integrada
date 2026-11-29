# Assistente fiscal do Escriture · integração v1

O botão **Assistente fiscal** aparece no topo do módulo Fiscal, com a empresa ativa e a permissão de leitura de importações, somente após a habilitação no servidor. O painel usa a sessão do Escriture. O navegador nunca fala diretamente com o Assistant Core e não recebe token, configuração de destino nem recurso para executar comandos livres.

## O que funciona

- **Consultar pendências de XML:** conta resumos sem XML integral e documentos com mais de uma versão integral no acervo **DF-e/NF-e da matriz**. Um resumo que já tem XML integral não conta como pendência nem como divergência. Eventos não são documentos a escriturar.
- **Prévia para revisar a escrituração:** verifica XMLs completos classificados, de direção reconhecida e ainda não localizados no cadastro fiscal quando a origem é produção. Usa as permissões locais `fiscal.imports:read/import` e `fiscal.documents:book`. O botão não cria rascunho, importação, título, evento ou lançamento; só retorna contagens. Para escriturar, o operador usa a tela de DF-e e confirma pelo fluxo existente.
- **Orientações:** perguntas predefinidas e sem texto livre. O Escriture envia somente a pergunta genérica escolhida, nunca dados, prompts com nomes/CNPJ ou metadados de documentos. Fontes do Core são exibidas como texto, não HTML. Artigos de demonstração não aparecem como orientação operacional de uma empresa.
- O recorte usa a competência ativa como **mês de emissão da NF-e**, o ambiente padrão cadastrado e metadados previamente classificados de até 100 recibos. Competência de escrituração não é inferida. O painel avisa quando o resultado é parcial. NFSe/ADN, filial, NFStock, outros meios de ingestão, material legado não classificado, manifestação e consulta de SEFAZ não fazem parte deste recorte. Não confundir contagem zero no recorte com ausência de pendências em outras fontes.

## Instalação remota ou privada (mesmo contrato/painel)

Parâmetros fornecidos apenas ao processo backend, fora do Git. A instalação permanece desligada se faltar configuração válida. Não reutilize um token de API ou senha:

| Parâmetro | Valor |
|---|---|
| `ESCRITURA_ASSISTANT_ENABLED` | `0` (padrão) / `1` (habilitar) |
| `ESCRITURA_ASSISTANT_URL` | Origem HTTPS do serviço central, sem usuário/senha, path ou query. Em rede Docker privada dedicada admite-se exatamente `http://core:8000`. |
| `ESCRITURA_ASSISTANT_SECRET` | Segredo aleatório exclusivo de pelo menos 32 bytes. Injetado via configuração protegida, sem publicação na UI ou em histórias/logs. |
| `ESCRITURA_ASSISTANT_INSTALLATION` | Identificador estável não sensível da instalação (minúsculas, números/hífen, 2 a 48 caracteres); exemplo `escritorio-a`. |

- **Remoto:** use o endereço HTTPS com certificado válido. Em Docker, use o overlay [compose.assistant-remote.example.yaml](../deploy/compose.assistant-remote.example.yaml). Não combine os dois overlays. Apenas dois endpoints fixos são acessados; sem redirecionamento, sem proxy herdado do ambiente e com limites de tempo e resposta.
- **Privado:** carregue a mesma imagem aprovada do Core, execute-a sem publicar porta, como serviço `core`, e coloque Escriture e Core em rede Docker privada dedicada. A pilha do Core usa DNS `core:8000`. Mantenha essa rede restrita aos dois serviços, sem outros containers com acesso; os dados fiscais continuam no Escriture. O Compose base permanece canônico e não habilita o assistente. O exemplo opcional [compose.assistant-private.example.yaml](../deploy/compose.assistant-private.example.yaml) agrega a rede/serviço, sem porta publicada. Defina a imagem aprovada por digest (ou tag local do artefato), política JSON e diretório privado de estado (UID 10001); valide com `docker compose -f compose.yaml -f deploy/compose.assistant-private.example.yaml config --quiet` em homologação. Não imprima a configuração resolvida, que contém segredos. O exemplo não baixa nem publica uma nova imagem.
- O administrador do Core cadastra o emissor `escriture` com o segredo e uma lista explícita de tenants/perfis: valores `<instalação>:<id-da-empresa>` e o nome do perfil nativo do Escriture. Escopos: `catalog` mais `action:xml_pending`, `action:bookkeeping_preview` e/ou `knowledge`. Não compartilhe a mesma chave entre instalações do Escriture: o Core v1 vincula uma chave a cada emissor. Hosts distintos do mesmo produto precisam de instâncias/receptores isolados até haver chaves por instalação no contrato.
- Nos dois modos, quando Core desativa um recurso, o host não executa. O processo Escriture exige também ACL local em cada pedido e revalida sessão, empresa, competência e perfil depois de consultar o Core. O destino não é passado pelo operador/browser.

## Troca de dados e limites

Host → Core: GET `/v1/contracts` e POST `/v1/knowledge/escriture/answer`. Bearer HS256 com emissor/audiência, instalação+IDs, perfil, escopo, validade 45 s e UUID de uso único. IDs não contêm nome, e-mail, CNPJ, NSU ou chave da NF-e. Nenhum conteúdo do documento nem contagem fiscal vai ao Core. Só no Escriture: rotas same-origin `/api/companies/{cid}/assistant/v1/{catalog,actions/…,knowledge/…}`, cookie de sessão, header `X-Assistant-Period` e respostas sem cache. Não há executor remoto, forwarding, abertura de porta ou alteração de contrato dos fluxos anteriores.

## Validar e desligar

`PYTHONPATH=.:tests python -m unittest test_assistant_core.AssistantTests` roda com identificadores sintéticos, sem comunicação fiscal e sem abrir XML. Para testar a fronteira com uma cópia local do Core: `PYTHONPATH=.:tests python scripts/qa_assistant_core.py /caminho/assistant-core`. Usa receptores efêmeros em loopback e TLS sintético/DNS privado emulado, não uma instalação oficial. Para verificar o painel na mesma sessão use o frontend compilado, instale Playwright e informe o executável de teste em `ESCRITURA_ASSISTANT_TEST_CHROMIUM`. Consulte os dois botões e confirme que o resultado aparece sem documentos no Core. Troque de empresa ou competência e confirme que o painel e os resultados são descartados. Se o Core parar, as rotas do assistente falham sem retroceder para demo; os menus fiscais continuam utilizáveis.

Para rollback, desligue `ESCRITURA_ASSISTANT_ENABLED`, reinicie só o Escriture e revogue o segredo no Core quando não houver outro consumidor. Nenhuma migration, conversão de dados, limpeza de impostos, release ou alteração de tabelas é necessária.
