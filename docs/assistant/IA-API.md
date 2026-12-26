# Assistente por API — Core 0.8.0

O avatar móvel permanece disponível na aplicação autenticada. Clique para conversar;
arraste para reposicionar; Alt + setas também move e ESC fecha o chat. O botão +
anexa arquivos diretamente. Ao concluir uma gravação, a transcrição habilitada inicia automaticamente
e devolve texto editável ao rascunho. Não envia a mensagem sozinho.

## Configuração

Abra Sistema → Assistente · IA com perfil administrador. Informe a chave da API,
consulte a lista de modelos, escolha o modelo do agente e ative a conversa. Configure voz,
limite de resposta e compartilhamento de dados conforme necessário. Salvar não
consome API. A chave não retorna ao navegador; o Core a armazena cifrada.
A integração de IA atual usa a credencial da API. Novos provedores dependem de adaptadores instalados no núcleo.

Mensagens digitadas seguem para a API quando ativada. Anexos originais permanecem
na aplicação. Para a IA ler análises/resultados privados, o administrador deve
permitir e o usuário deve marcar o compartilhamento por conversa, com possibilidade de revogação. Sem isso,
os resultados nativos continuam visíveis localmente nos cartões. A IA propõe;
a gravação exige a aprovação da versão exata da prévia no sistema.

## Pacote e atualização

O Compose normal inclui assistant-core, sem porta pública. O `.env` define
`ASSISTANT_CORE_IMAGE=ghcr.io/wkarts/argws-assistant-core:latest`, com fallback
para a mesma imagem e `pull_policy: always` no serviço. Não instale um servidor
central nem clone outro projeto.
O backend importa o SDK do mesmo Core e acessa o serviço pela rede privada. A interface é sempre servida pelo SDK empacotado no host; o serviço antigo
não pode substituir seus arquivos. Versões diferentes do SDK e do serviço são
informadas pela integração. O host continua responsável pela sessão, permissões e execução pelos serviços nativos.

O Core usa volumes assistant_state e assistant_transport exclusivos do projeto
Compose; o backend só lê o transporte. Nunca compartilhe esses volumes entre
instalações. Preserve o nome do projeto nas atualizações. Não execute down -v.
O Compose não faz a saúde do sistema manual depender da saúde da IA.

O Core publica `latest` em toda release estável. Pull/up atualiza essa imagem;
reiniciar o contêiner não baixa outra versão. Para selecionar uma versão ou digest,
altere `ASSISTANT_CORE_IMAGE` no `.env`. Aplicação e Core devem permanecer compatíveis.
O `deploy/assistant-image.lock.json` registra SDK, revisão e digest usados na
validação e distribuição offline; não substitui a seleção online no `.env`.
Não há download de código ou modelo de IA na inicialização.
Obter imagem privada pode exigir acesso ao pacote GHCR no primeiro pull/build.
Nenhuma credencial de publicação acompanha o produto.

O pacote offline de imagens do Escriture inclui a imagem do Core. Após docker load,
use compose.yaml com compose.offline.yaml, o .env do pacote e --pull never; mantenha
os arquivos lado a lado. O serviço inicia sem registro/Hub. Conversa com IA e voz
precisam da API online. O perfil local pode manter operações manuais e propostas,
mas não fornece um modelo de IA offline.

Backup/restauração precisa cobrir banco/arquivos do host e ambos os volumes do Core.
O backup nativo do host ainda não inclui automaticamente os volumes OCI; faça uma
cópia consistente com os serviços parados. Rollback usa pacote e volumes compatíveis
do mesmo ponto. Não se declara homologação completa de recuperação nem réplicas.

## Conhecimento e evidências

assistant.knowledge.json seleciona manuais do próprio repositório; o build empacota
texto e SHA-256. A resposta pode citar essas fontes. Isso é consulta documental,
não treinamento nem prova de cobertura total. A matriz native-inventory.md mantém
as rotinas ainda sem ferramenta. O catálogo avançado fica em Mais opções, fora
da conversa principal. O contrato legado v1 permanece compatível.

Os testes usam protocolo da API controlado, documentos fictícios e serviços nativos.
Não houve chave real, consumo pago, emissão, transmissão fiscal ou deploy real.
A qualidade de um modelo real ainda depende de homologação autorizada na instalação.

Consulte [Operação por pedido](OPERACAO-POR-PEDIDO.md) para filtros flexíveis, acervo sincronizado e capacidades nativas.

Veja [CONVERSA-CONTEXTO.md](CONVERSA-CONTEXTO.md) para resposta progressiva, movimento e redimensionamento da conversa.

## Seleção do modelo nos parâmetros

Informe a chave da API e use **Atualizar lista de modelos**. Escolha em **Modelo do agente** o identificador que será usado nas conversas e salve. A lista vem da API com os modelos disponíveis para a credencial; é possível buscar pelo nome. Para voz, selecione separadamente o modelo de transcrição. A consulta não salva a chave em edição nem ativa a IA.

O modelo salvo é usado exatamente nas próximas respostas, inclusive após reinício. Uma falha na lista preserva a seleção. Um modelo anteriormente salvo e ausente na consulta permanece identificado; não há troca automática. Escolha um modelo compatível com a finalidade, pois o catálogo também pode incluir modelos de imagem, áudio e outras modalidades. A janela aberta atualiza a indicação do modelo após a alteração.

## Envio e voz

Ao enviar, a mensagem aparece imediatamente e permanece visível durante a atualização do histórico. O chat acompanha a resposta sem precisar fechar a janela. Os anexos mostram progresso e tempo de envio; a confirmação aparece depois da validação.

Clique no microfone para gravar. A tela informa o estado e o tempo decorrido. Ao escolher **Concluir gravação**, o agente transcreve automaticamente e acrescenta o texto ao campo da mensagem, mantendo o rascunho existente. Revise e use **Enviar**. **Descartar** encerra a gravação; durante a transcrição, cancela o acompanhamento e impede que um resultado atrasado seja inserido.
