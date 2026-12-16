# Telecode AI · instruções para agentes

> Comece pelos [comandos](COMANDOS.md). Para limites e autenticação consulte [LIMITES.md](LIMITES.md). Para sincronização leia [Continuar uma conversa](README.md#continuar-uma-conversa-no-desktop).

## Mensagens do Telegram

Antes de criar ou alterar painéis, respostas, alertas, históricos ou fixados, leia o [guia de formatação do Telegram](FORMATACAO-TELEGRAM.md). Use Rich Text nos blocos estruturados. Separe assuntos com uma linha vazia e campos relacionados com uma quebra simples. Coloque a renovação abaixo do saldo, mantenha avisos visíveis e preserve o fixado com até duas linhas e um único botão contextual.

Reutilize `bot/telegram_rich.py` e `bot/desktop_ui.py`. Preserve o texto original e a alternativa legível com entidades nativas. Ao mudar rótulos ou emojis, confira os seletores do formatador e valide os dois formatos com `tests/test_telegram_presentation.py`.

## Onde trabalhar

- Para [execução por projeto](WINDOWS.md#execução-pelo-telegram), confira a política em core/project_access.py, o transporte em core/project_channel.py e core/project_mcp.py, o turno em core/account_desktop.py e a revisão privada em bot/project_review.py. Preserve o padrão Conversa, a retomada pelo ID original, a trava por sessão e o terminal desabilitado. Teste recusas, mudança de conta e revisão com tests/test_project_access.py e os dois testes de integração de projeto e conversa em perfis temporários.

- Para o [aplicativo Windows](WINDOWS.md), consulte `windows/App.cs`, `Main.xaml`, `Runtime.cs` e `bridge.py`. Mantenha os dados do perfil fora da instalação, o token fora da linha de comando e a parada serializada com o fluxo do Telegram. Para administração local e limites veja `windows/Admin.cs`, `bot/windows_admin.py` e `tests/test_windows_admin.py`. Valide a revisão do painel antes de alterar vínculos. Para a migração consulte `core/windows_import.py` e [o procedimento do Windows](WINDOWS.md#migrar-do-script-para-o-aplicativo). Confira `tests/test_windows.py` e `tests/test_windows_import.py`. Para distribuir, veja `windows/Build.ps1`, `Release.cs`, `Setup.iss` e `Test-Installer.ps1`. Use `-Test` em builds de validação. Não gere uma nova chave para atualizar instalações existentes. Não publique sem autorização.

- `run.py` seleciona o modo e executa comandos locais. `bot/access.py` valida o proprietário e o chat privado antes dos comandos privados. No Desktop com envio, `bot/forum.py` intercepta os demais chats no grupo de handlers -2 e sempre encerra a atualização. Nunca faça o filtro privado aceitar grupos.
- Para [tópicos do fórum pessoal](TOPICOS.md), consulte `bot/forum.py`, `bot/group_migration.py`, `bot/group_commands.py`, `bot/topic_picker.py`, `bot/topic_sync.py`, `bot/topic_origin.py`, `bot/topic_import.py`, `bot/topic_manage.py`, `bot/topic.py`, `bot/selection.py`, `core/account_desktop.py` e `tests/test_forum.py`. Preserve o vínculo com o projeto, o pareamento, a árvore original e a sessão autorizada. Nunca reutilize user_data do privado em tópicos. O executor e os recibos são compartilhados. Revalide participantes e permissões antes de publicar e antes de iniciar um turno.
- Desktop usa `bot/desktop.py`, `core/desktop.py`, `core/desktop_profiles.py`, `core/desktop_rpc.py` e `core/desktop_outbox.py`. Mantenha o ID da conversa original, a paginação integral do texto, a confirmação do envio e o recibo de recuperação. Para o seletor de contas leia [CONVERSAS.md](CONVERSAS.md), `bot/conversation_accounts.py`, `core/account_desktop.py`, `core/conversation_routes.py` e `core/conversation_rpc.py`.
- [Histórico e gráficos](CONSUMO.md) usam `core/token_history.py`, `core/usage_charts.py`, `bot/usage_charts.py` e `windows/Admin.cs`. Valide `tests/test_token_history.py` e a prévia `tests/chart_demo.py` com o Python empacotado. Não atribua tokens ao criador da conversa nem converta tokens em percentual de cota.
- [Prazos e previsões](LIMITES.md#prazo-e-ritmo-por-conta) usam `core/consumption.py`, `core/limit_display.py` e `tests/test_consumption.py`. Preserve a edição privada pelo Telegram sem confirmação local e a conferência da conta antes da troca.
- Limites usam `bot/desktop_usage.py` e `core/desktop_usage.py`. Perfis e transporte ficam em `core/usage_profiles.py` e `core/usage_rpc.py`. Um cadastro para limites não autoriza conversas.
- Para arquivar, restaurar ou remover contas, use `bot/account_lifecycle.py` nos dois painéis e mantenha os perfis arquivados fora das rotas de execução. Para [menus e apelidos](COMANDOS.md#menu-e-mensagem-fixada), consulte `bot/desktop_panels.py`, `bot/desktop_ui.py`, `bot/account_names.py` e `core/telegram_settings.py`. Preserve a origem das falas nos dois formatos. Cacheie apenas navegação de leitura. Confirmações de envio, permissão, cadastro e restauração continuam de uso único.
- Somente a listagem e a edição de apelidos no privado de `/accounts` exibem o endereço verificado ao vivo. Preserve a máscara nos índices locais e use apelido ou número e tipo nos outros painéis. A [permissão de cópia](COMANDOS.md#cópia-de-mensagens) vale para todos os painéis, alertas e respostas do privado pareado, inclusive os que exibem e-mail. Ao mudar a proteção, envie uma mensagem nova e substitua somente o fixado do bot. Mantenha a proteção de grupos independente. A URL privada de login fica no PC. Consulte `core/login_clipboard.py` e `tests/test_login_options.py` antes de alterar a cópia local.
- Os [alertas do Desktop](COMANDOS.md#alertas-do-desktop) usam `core/desktop_alerts.py` e `bot/desktop_alerts.py`. Para eventos adicionais, `core/desktop_events.py` lê incrementalmente registros do Desktop vinculados ao projeto e à conta autorizada. Retenha apenas sinais técnicos. Teste em `tests/test_desktop_alerts.py`. Nunca encaminhe conteúdo de ferramentas nem responda a pedidos do Codex pelo monitor.
- A [retomada automática](COMANDOS.md#retomada-automática) fica em `bot/selection.py`. Revalide a seleção sem restaurar confirmações ou executar turnos. A publicação de comandos e a mensagem fixada ficam em `bot/private_menu.py`. Use escopo de chat para o dono pareado, inclusive no modo isolado. Preserve o filtro de acesso antes dos callbacks. Nunca inclua conteúdo da conversa ou botões de escrita no fixado nem remova os demais fixados do usuário. Teste em `tests/test_desktop_menu.py`.
- Para a [liberação por conversa](CONVERSAS.md#liberar-conversa-do-pc), consulte `bot/conversation_release.py`, `core/conversation_release.py` e `tests/test_conversation_release.py`. O arquivamento manual fica com o proprietário no Desktop. Preserve a confirmação específica para restaurar, a consulta somente leitura dos índices e a conferência do arquivo antes e depois. Não adicione `thread/archive` à lista de operações do bot.
- O modo isolado tem outros handlers em `bot/tg_bot.py` e `bot/handlers/`. Não reutilize o gerenciador de logins isolado no Desktop.
- O servidor local, a janela do Codex e o perfil escolhido no Telegram podem indicar espaços diferentes. Preserve a autorização local por projeto e a [exclusividade por conversa](CONVERSAS.md#bloqueio-por-conversa) de `core/conversation_lock.py`. Uma fila sem conta vinculada não serve como alternativa quando uma seleção falha. Valide usuário e espaço antes e depois das consultas. E-mail e tipo são rótulos de exibição.

## Central de Segurança

Consulte [Segurança no Windows](WINDOWS.md#central-de-segurança), windows/Security.cs, windows/bridge.py, core/security.py e bot/security.py. Preserve a parada segura, o descarte ao desbloquear, o controle local da sessão restrita e a verificação antes do envio ao Codex. A auditoria só aceita eventos enumerados. Valide em perfis fictícios com os testes de segurança e migração. Nunca use credenciais reais como dados de teste.

## Cuidados

- Preserve o filtro de projeto, as listas de operações autorizadas, o pareamento, a proteção de mensagens e a invalidação por `/lock`. Não resuma nem copie históricos entre perfis.
- Não imprima nem versione `.env`, `data/`, arquivos de autenticação, provas de pareamento, retornos OAuth ou respostas brutas do servidor. Use dados fictícios e erros saneados nos testes.
- Use o fluxo oficial no PC para autenticação. Não peça códigos ou links no chat. Não consuma resets para validar uma consulta.
- Verifique o estado do Git antes de editar. Preserve trabalho paralelo. A execução de testes é separada da ativação de um bot real.

## Validação no Windows

Na raiz do projeto, use um ambiente virtual preparado conforme o [README](README.md). Execute estes comandos em um PowerShell de teste.

```powershell
$env:TELEGRAM_BOT_TOKEN = '123456:TEST'
$env:BOT_CODEX_HOME = Join-Path ([System.IO.Path]::GetTempPath()) ('telecode-tests-' + [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_conversation*.py'
$env:TELECODEAI_CODEX_INTEGRATION = '1'
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
git diff --check
```

As integrações usam processos do Codex com perfil temporário e modelo local simulado. Por padrão o teste de concorrência inicia instâncias do executável gerenciado. Para validar também instalações específicas, informe os caminhos absolutos dos binários oficiais conferidos em `TELECODEAI_TEST_DESKTOP`, `TELECODEAI_TEST_IDE` e `TELECODEAI_TEST_CLI` apenas no terminal de teste. Antes de aceitar outro SHA-256, confira a procedência do binário e a implementação da trava no Codex, teste em perfis descartáveis a disputa simultânea e confira os turnos na requisição ao modelo. Nunca desative a validação no bot.

Confira falhas e testes ignorados. Para uma verificação real autorizada, use outro terminal sem as variáveis de teste e `run.py --usage-check`. Não publique mensagens de teste em chats reais.
