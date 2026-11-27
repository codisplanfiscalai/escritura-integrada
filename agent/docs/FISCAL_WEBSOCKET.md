# Recepção fiscal por WebSocket

Nas configurações do Escritura Sync, habilite a API local e crie uma origem **WebSocket fiscal**. O ERP ou conector executado no mesmo computador usa `ws://127.0.0.1:61001/v1/arquivos/ws` (ou a porta configurada). Envie o token dessa origem no cabeçalho `Authorization: Bearer …` da negociação.

Cada mensagem de texto leva um objeto JSON com `filename` e `content_base64`. O receptor responde com `status` e `result`. O status 202 confirma a persistência local e retorna o SHA-256, o protocolo local e o indicador de duplicidade. A fila entrega o arquivo ao Escritura quando o servidor está disponível. Arquivos capturados também por pasta, API ou webhook conservam as respectivas origens.

Tokens são distintos por canal. A revogação é conferida a cada gravação, inclusive em conexão aberta. O receptor aceita conexões locais e encerrará sessões ociosas. Um ERP executado em outro computador pode usar uma pasta compartilhada ou um coletor autorizado junto ao Sync.
