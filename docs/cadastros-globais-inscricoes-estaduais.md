# Inscrições estaduais no cadastro global de terceiros
A opção **Cadastros → Terceiros → Novo/Editar terceiro** permite informar várias inscrições estaduais por UF, inclusive duas inscrições na mesma UF, com situação declarada, atividade (sim/não/não informada), fonte e data informada pela fonte. Os números são texto, preservando zeros iniciais. Não é consulta à SEFAZ, validação de regime nem comprovação de isenção.

- A manutenção global continua sendo administrativa e exige as permissões existentes; a leitura global não concede acesso ao cadastro local ou aos documentos de outra empresa.
- O campo opcional `data.profile` do cadastro global aceita apenas `ie_status` e `state_registrations` como informação compartilhada. Clientes anteriores que não enviam esse campo não removem os dados. Um perfil explícito pode ser editado, inclusive com uma lista vazia.
- O vínculo **Usar nesta empresa** copia a informação global revisada ao criar o cadastro local. O vínculo repetido é idempotente. Revisar o catálogo depois não modifica empresas já vinculadas, documentos, lançamentos ou títulos. O próximo vínculo recebe a versão atual.
- As informações de XML, observações, contatos e perfis locais anteriores continuam locais. Não há promoção automática da IE local, eliminação de duplicidade legada, regra fiscal automática ou troca de identidade.
- A tela atualiza a linha com a versão devolvida pelo servidor e suspende ações de linha durante a recarga para evitar o erro de versão obsoleta ao usar um cadastro recém-editado.

## Verificação
`python -m unittest -v test_shared_ie_profiles test_shared_registrations test_third_parties test_import_masters test_master_evidence` com PYTHONPATH incluindo tests; para PostgreSQL descartável, execute também `test_shared_ie_profiles.PostgresSharedIeTests` com ESCRITURA_POSTGRES_TEST_DSN. A entrada real da interface é verificada por `scripts/browser_shared_ie_profiles.py` (Chromium, duas empresas sintéticas, F8, criação/edição/vínculo). Não implica homologação na instalação real ou consulta cadastral externa.
