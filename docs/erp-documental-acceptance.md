# Recepção direta pelo ERP: contrato documental

Usar o servidor Escritura, não um endpoint de apuração. Por HTTPS:

1. GET /integrations/v1/companies/{cid}/batches/binding com Bearer
   exclusivo da origem, associado ao estabelecimento. A resposta oferece os
   modos aceitos e o padrão documental.
2. POST /integrations/v1/companies/{cid}/batches?establishment={CNPJ}&filename=lote.zip
   com os bytes originais como corpo e o mesmo Bearer. Não é necessário
   informar ambiente de Receita Federal. O limite de 8 MiB por requisição
   permanece; para ZIP aplicam-se também as proteções de descompressão.
3. HTTP 202 e protocolo/hash comprovam apenas a recepção durável.
   Se houver resposta incerta, reenviar os mesmos bytes no mesmo modo.
   GET /integrations/v1/companies/{cid}/batches/{protocol} informa processamento.
   CNPJ, credencial e empresa são verificadas na admissão e na leitura.
4. Na fila documental, documentos de produção válidos são elegíveis para
   prévia na competência; não enviar XML de teste para escrituração. TXT
   depende de leiaute cadastrado; EFD depende dos registros aceitos pelo
   importador. Não presumir obrigação, créditos ou autorização fiscal.

Um lote ZIP pode comportar XML real, XML de teste, EFD, TXT cadastrado e
um arquivo ilegível. O recibo conserva o original e distingue os estados;
a versão da prévia continua sujeita a contexto, permissões, competência,
cancelamento e integridade. O hash do membro é revalidado antes da prévia.
Não acessa o Fisco nem transmite evento. O mecanismo já existente de
contabilização automática só atua conforme configuração expressa da empresa.

Os modos legados BETA/PILOTO continuam disponíveis, inclusive a listagem
mista anterior. Os resultados de cálculo no recibo não são misturados
entre ambientes: origem XML validada por hash e ambiente exatos, sem
escolher uma linha arbitrária de memória. Arquivo desconhecido ou
rejeitado não é apresentado como validado por uma origem diferente.

O controle de fila documental é independente da seleção BETA/PILOTO da
Apuração Assistida; o processamento permanece centralizado no domínio
existente. Não implementa novos conectores externos, não modifica o
software de estação Windows/Linux/macOS nem cria binário Rust/Tauri.
