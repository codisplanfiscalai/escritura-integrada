# Assistente por API — Core 0.6.1

O avatar móvel permanece disponível na aplicação autenticada. Clique para conversar;
arraste para reposicionar; Alt + setas também move e ESC fecha o chat. O botão +
anexa arquivos diretamente. A transcrição, quando habilitada, exige confirmação de
envio da gravação e devolve texto editável ao rascunho. Não envia a mensagem sozinho.

## Configuração

Abra Sistema → Assistente · IA com perfil administrador. Informe a chave OpenAI,
o identificador do modelo com acesso no projeto e ative a conversa. Configure voz,
limite de resposta e compartilhamento de dados conforme necessário. Salvar não
consome API. A chave não retorna ao navegador; o Core a armazena cifrada.
Somente a OpenAI está implementada. Não é login da assinatura ChatGPT.

Mensagens digitadas seguem para a API quando ativada. Anexos originais permanecem
na aplicação. Para a IA ler análises/resultados privados, o administrador deve
permitir e o usuário deve marcar o compartilhamento por conversa, com possibilidade de revogação. Sem isso,
os resultados nativos continuam visíveis localmente nos cartões. A IA propõe;
a gravação exige a aprovação da versão exata da prévia no sistema.

## Pacote e atualização

O Compose normal já inclui assistant-core, sem porta pública, por digest registrado
em assistant-image.lock.json. Não instale um servidor central ou clone outro projeto.
O backend importa o SDK do mesmo Core e acessa o serviço pela rede privada. O host
continua responsável pela sessão, permissões e execução pelos serviços nativos.

O Core usa volumes assistant_state e assistant_transport exclusivos do projeto
Compose; o backend só lê o transporte. Nunca compartilhe esses volumes entre
instalações. Preserve o nome do projeto nas atualizações. Não execute down -v.
O Compose não faz a saúde do sistema manual depender da saúde da IA.

Uma versão nova do Core entra por atualização revisada do pacote do hospedeiro,
com novo SHA/digest, sem latest nem download de código a cada início. Esta revisão
fixa o [pacote 0.5.0-dev.8.g109485f353fb](https://github.com/wkarts/ARGWS-Assistant-CORE/releases/tag/0.5.0-dev.8.g109485f353fb),
com a mesma revisão e integridade no SDK e na imagem OCI.
Obter imagem privada pode exigir acesso ao pacote GHCR no primeiro pull/build.
Nenhuma credencial de publicação acompanha o produto.

O pacote offline de imagens do Escriture inclui a imagem do Core. Após docker load,
use compose.yaml com compose.offline.yaml, o .env do pacote e --pull never; mantenha
os arquivos lado a lado. O serviço inicia sem registro/Hub. Conversa GPT e voz
precisam da API online. O perfil local pode manter operações manuais e propostas,
mas não fornece um modelo GPT offline.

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

Os testes usam protocolo OpenAI controlado, documentos fictícios e serviços nativos.
Não houve chave real, consumo pago, emissão, transmissão fiscal ou deploy real.
A qualidade de um modelo real ainda depende de homologação autorizada na instalação.

Consulte [Operação por pedido](OPERACAO-POR-PEDIDO.md) para filtros flexíveis, acervo sincronizado e capacidades nativas.

Veja [CONVERSA-CONTEXTO.md](CONVERSA-CONTEXTO.md) para resposta progressiva, movimento e redimensionamento da conversa.
