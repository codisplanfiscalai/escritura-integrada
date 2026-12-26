# Conversa e operações por empresa e competência

O contexto mostrado no avatar acompanha a aplicação: mês sugerido ou competência
livre no exercício selecionado. Competência livre não significa o mês do relógio.
O mês interno da sessão permanece um detalhe da navegação e não substitui filtros.

O usuário pode pedir, por exemplo:

- “Consulte os documentos de janeiro a novembro de 2026.”
- “Prepare a escrituração dos XMLs do NF-Stock desse intervalo.”
- “Gere o livro de entradas da empresa pelo código informado, em setembro de 2026.”
- “Corrija o recebimento deste lançamento para a data que informei.”
- “Crie um centro de custo”, “prepare este lançamento contábil” ou “prepare a baixa deste título”.

As ferramentas resolvem nomes/códigos de empresas autorizadas no backend. Destinos
ambíguos não recaem silenciosamente sobre a empresa ativa. A prévia exibe empresa,
estabelecimento, ambiente, competências, itens, efeitos e pendências. Não é preciso
alterar F8 para uma operação em outro mês. Intervalos aceitam até 60 competências
por operação; paginação indica resultados parciais e não significa conclusão geral.

A caixa de entrada sincronizada usa os originais e a seleção nativa `intake`.
Preparar não cria importações nem documentos. Após aprovação, o mesmo importador e
serviço de escrituração usados manualmente gravam somente os itens aptos. Duplicados
são identificados; regra de CFOP ausente, recebimento incerto, XML incompleto,
versões conflitantes, cancelamento ou competência fechada continuam pendências
nativas. Não se inferem enquadramentos fiscais nem se criam títulos financeiros.

O compartilhamento de resultados com o serviço de IA é uma escolha revogável por conversa,
desativada inicialmente e subordinada à configuração da instalação. Não reenvia
originais. Alterar a configuração de IA invalida a escolha anterior. Gravação exige
aprovar a versão exata da prévia mesmo quando a leitura foi autorizada.

As consultas adicionais usam projeções nativas explícitas. Centros de custo,
lançamentos/estornos contábeis, títulos/baixas e fechamento/reabertura de competências
têm comandos separados, permissões próprias e comprovante persistente. Baixa não
faz pagamento bancário; escrituração não emite nem transmite documento fiscal.
Nenhuma ferramenta aceita URL, SQL, shell ou nome livre de método/tabela.

## Evidência e limites

`tests/test_assistant_workflows.py` executa serviços reais em bases descartáveis:
empresa distinta, seleção livre/fixa, intervalos entre anos, XML sincronizado,
prévia sem gravação, escrituração, repetição, correção, livros oficiais, concorrência,
consulta de cada projeção nativa registrada, contabilidade, financeiro, competências
e acesso negado. A mesma suíte é exigida com PostgreSQL real no CI.

`tests/test_assistant_operator.py` preserva anexos, contexto privado e administração.
O Core tem testes de consentimento/revogação e Chromium desktop/móvel. Modelos de
protocolo em testes substituem somente o provedor pago, não os serviços nativos.

Esta revisão amplia capacidades e corrige os bloqueios observados. A matriz geral
continua distinguindo operações comprovadas de lacunas: rotinas fiscais especializadas,
SPED, transmissão, automações e todas as operações dos demais módulos não estão
implicitamente implementadas pelo simples fato de possuírem uma consulta no catálogo.
