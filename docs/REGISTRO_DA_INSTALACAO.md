# Registro do sistema e white-label no Escriture

**Local:** Sistema → Registro do sistema → Identidade visual. Alteração global, sem depender de empresa ou filial selecionada. A organização mostrada na imagem original (“Codisplan / Gestão do escritório”) deixou de ser fixa; se o rodapé estiver em branco, utiliza o nome da instalação e omite o subtítulo.

**O administrador pode alterar:** nome visível, nome curto no PWA, nome e subtítulo de rodapé, paleta primária/secundária, tipografia e identidade visual. É possível enviar logo normal, logo para fundo escuro, ícone quadrado e fonte WOFF2 autorizada, com 1 MiB por arquivo. As imagens são convertidas para PNG, e o ícone gera favicon, Apple Touch Icon e variantes PWA. O arquivo e a opção de fonte são ações separadas: publique o WOFF2 e selecione a fonte no formulário. Remover o WOFF2 restaura a fonte do sistema. A marca Escriture é o padrão inicial.

Os dados públicos são só os escolhidos para a apresentação. Não publique cadastros pessoais, tokens ou CNPJ no rodapé. A edição é admin-only, auditada, protegida por CSRF e revisão. A demonstração não permite publicar. As imagens e a fonte ficam na base existente; o cadastro fiscal, a autorização por empresa e o login continuam separados. Não há mudança no domínio, no identificador do PWA, nas rotas existentes, na API dos clientes/Sync, nem em armazenamento de sessão. Dispositivos com PWA anterior já instalado podem atualizar nome e ícone no ritmo do navegador.

**Usuários, perfis e segurança:** a segunda subguia dá acesso à gestão existente e ao 2FA da própria conta. O TOTP é opcional e não altera permissões nem a credencial do Sync. Consulte [Verificação em duas etapas](WEB-MFA.md).
