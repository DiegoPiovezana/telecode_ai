# Telecode AI

No Windows, o modo Desktop abre as conversas originais do Codex no Telegram e permite continuar uma delas por texto, com confirmação. O modo isolado usa um perfil separado para novas tarefas e anexos.

Consulte o [guia de comandos](COMANDOS.md), o [cadastro e diagnóstico de limites](LIMITES.md) e as [orientações para o Codex](AGENTS.md).

Para separar as conversas por tópico, veja [Grupo privado com tópicos](TOPICOS.md). O cadastro do grupo e a escolha das contas passam pelo chat privado.

## Aplicativo para Windows

Com o instalador, abra `TelecodeAI-Setup.exe` e siga o [assistente do Telecode AI](WINDOWS.md). Cada pessoa conecta seu próprio bot e confirma o pareamento no PC. Python e as dependências do modo Desktop já acompanham o instalador. Para compilar o instalador ou preparar uma atualização, consulte [Compilar e publicar](WINDOWS.md#compilar-e-publicar).

## Início no Windows

As etapas abaixo são para executar o código-fonte. Se você usa o aplicativo, não inicie o script com o mesmo bot.

Use Python 3.11 ou mais recente, Codex com o App Server local disponível e uma conversa privada com o seu bot. No PowerShell, na pasta do projeto, prepare o ambiente na primeira instalação.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
codex app-server daemon version
.\.venv\Scripts\python.exe run.py --desktop
```

Preencha `TELEGRAM_BOT_TOKEN` no `.env` com o token do [BotFather](https://t.me/BotFather) antes de iniciar o bot. Mantenha o terminal aberto ou use `iniciar_bot.ps1` para iniciar em segundo plano. O modo Desktop é o padrão. Com `--project "C:\caminho\projeto"`, o menu se limita àquela pasta exata. Sem esse filtro, a conta pareada pode consultar as conversas interativas locais que o Codex retorna.

1. Envie `/id` ao seu bot no privado. Enquanto não houver pareamento, somente `/id` e `/start` respondem com o ID do próprio remetente.
2. Toque em **Copiar ID**. No computador, abra [parear_bot.pyw](parear_bot.pyw) e confirme o número que você recebeu. Também é possível executar `.\.venv\Scripts\python.exe run.py --pair` em outro terminal. Nunca envie token, senha ou chave de acesso pelo chat.
3. Abra o [menu principal](COMANDOS.md#menu-e-mensagem-fixada) com `/menu` ou `/start`. Toque em **💬 Conversas** para escolher um histórico e navegar pelos turnos. O fixado mostra o título curto, os saldos de 5h e semanal e um único botão contextual. Use `/refresh` para atualizar. Em **🔐 Permissões**, gerencie a [retomada automática após reiniciar](COMANDOS.md#retomada-automática) e escolha se quer [copiar e encaminhar mensagens](COMANDOS.md#cópia-de-mensagens).
4. Para revogar o acesso, envie `/lock` ou execute `.\.venv\Scripts\python.exe run.py --unpair`. A revogação remove as autorizações de contas do bot. Uma troca de token também exige novo pareamento. Para mudar apenas a conta do Codex, veja [Trocar de conta](#trocar-de-conta).

O vínculo local confere o ID do Telegram, o bot, o usuário do Codex e o workspace. Não compartilhe o perfil do Windows, o arquivo de pareamento nem o perfil do Codex.

## Continuar uma conversa no Desktop

Por padrão o bot permite apenas leitura. Depois de parear, encerre a instância anterior do bot e inicie a entrada de texto para uma pasta específica. Substitua o caminho pelo projeto permitido.

```powershell
.\iniciar_bot.ps1 -Project 'C:\caminho\projeto' -AllowInput
```

Para iniciar no terminal, use `.\.venv\Scripts\python.exe run.py --desktop --project "C:\caminho\projeto" --allow-input`. Deixe o PC ligado e o bot rodando. O Codex Desktop e o VS Code podem continuar abertos em outras conversas.

1. Em `/accounts`, toque em **Autorizar Conta N no PC**. Confira o usuário, o espaço e a pasta na confirmação do Windows. O cadastro de limites por si só não autoriza conversas.
2. Abra `/accounts` novamente, toque em **Usar Conta N** e escolha uma conversa em `/chats`. A conta escolhida vale para os próximos envios do Telegram. O login do aplicativo é preservado.
3. Conclua o turno no PC. Use `/refresh` no Telegram para ver o último turno e o [indicador de disponibilidade](CONVERSAS.md#como-continuar-a-conversa-aberta). Se aparecer **Leitura**, toque em **Escolher conta de envio** e volte por **Verificar conversa original**. Se a conversa continuar carregada depois da troca de aba, toque em [🔓 Liberar conversa do PC](CONVERSAS.md#liberar-conversa-do-pc).
4. Escreva e confira o destino. **Enviar e receber esta resposta** acompanha o pedido por até 2 min 30 s. **Enviar e consultar manualmente** permite consultar com `/status`. Por padrão, o bot só conversa. No aplicativo Windows, habilite [execução pelo Telegram](WINDOWS.md#execução-pelo-telegram) por projeto para ler e editar código com revisão.
5. Aguarde a conclusão em `/status` ou a resposta automática para retomar a mesma conversa no PC. Se aparecer **Conversa em uso**, o bot não enviou o texto. Se o estado ficar incerto, consulte a [recuperação](CONVERSAS.md#recuperação) antes de reenviar.

O bot usa o [App Server do Codex](https://learn.chatgpt.com/docs/app-server) para retomar a conversa paginada pelo ID original. O processo do perfil autorizado usa o índice local do Desktop e a própria autenticação. O bot não copia o histórico, não produz resumos nem controla a compactação interna do Codex. Consulte [contas, execução e limites da sincronização](CONVERSAS.md).

O texto que você abre ou recebe passa pelo Telegram. O bot divide mensagens longas em partes, mantém anexos, raciocínio e saídas de ferramentas no PC e bloqueia alguns padrões de credenciais. Essa filtragem é incompleta. Não abra conversas confidenciais no Telegram. Os [alertas do Desktop](COMANDOS.md#alertas-do-desktop) vêm ativos e podem incluir o título e a pasta de outra conversa autorizada. As prévias da resposta final ficam desativadas por padrão. Se você as ativar em Permissões, até 180 caracteres podem aparecer nas notificações do celular. Abra o histórico pelo botão do aviso. Os recibos em `data/desktop-queue.sqlite` guardam identificadores opacos e o estado do envio, sem o texto das mensagens.

## Limites de várias contas

No Telegram privado, abra `/accounts` → **➕ Adicionar conta** e [escolha o navegador ou a cópia do link no PC](COMANDOS.md#adicionar-uma-conta-a-partir-do-telegram). Autorize no computador, escolha o espaço no login oficial e confirme a máscara e o tipo no Windows. Repita para cada espaço. Confira os endereços completos em `/accounts` e defina nomes curtos em **✏️ Apelidos**, dentro de **Opções de contas** quando o envio estiver habilitado. Você também pode abrir [configurar_uso.cmd](configurar_uso.cmd) no PC. Use `/usage` ou `/quota` para consultar o saldo disponível de 5h e semanal, os horários de renovação e os resets bancados. A consulta preserva a conta do Desktop e a conversa aberta.

As sessões de limites usam perfis separados do Codex com o cofre do Windows. O botão não concede acesso a conversas. Para conferir localmente execute `.\.venv\Scripts\python.exe run.py --usage-check`. Veja os [comandos e as etapas de login](COMANDOS.md) e as [proteções e limitações](LIMITES.md).

## Trocar de conta

Com `--allow-input`, use `/accounts` para escolher qual conta processará a próxima mensagem. O ✅ marca a seleção do Telegram. **Verificar conversa original** permite voltar ao mesmo ID se a conta e a pasta permitirem. A troca descarta rascunhos e exige concluir envios pendentes. Um perfil recém-conectado começa com permissão apenas para limites. A autorização para conversas é específica para o projeto e precisa de confirmação no PC.

No modo de leitura, `/accounts` mostra o login do servidor local. Use [registrar_conta.cmd](registrar_conta.cmd) apenas para autorizar a leitura desse login. O servidor local pode ter uma sessão diferente da janela do aplicativo. Veja as [diferenças entre os modos](CONVERSAS.md).

## Perfil isolado

Use `.\.venv\Scripts\python.exe run.py --isolated` com o modo Desktop encerrado. Para autorizar apenas o perfil isolado, use `--isolated --pair`. O perfil do bot fica em `data/codex-home/` por padrão. O perfil isolado usa escrita na pasta de trabalho e aprovação sob demanda. Nesse modo, `/accounts` gerencia apenas as contas do perfil isolado, sem migrar as conversas do Desktop.

O seletor consulta o catálogo da conta a cada abertura, incluindo os níveis de raciocínio retornados pelo servidor. Se a sessão não permitir essa consulta, usa todas as páginas de `model/list` do Codex e informa a origem no menu. Mantenha o Codex atualizado: versões antigas podem retornar um catálogo sem os lançamentos recentes. Para usar uma instalação específica, configure `BOT_CODEX_BIN` no `.env` com o caminho do executável `codex.exe`.

## Comandos do modo isolado

| Comando | Ação |
| --- | --- |
| `/new` | Nova conversa |
| `/chats` | Histórico de conversas |
| `/projects` | Trocar de projeto |
| `/draft` | Revisar textos e anexos antes de enviar |
| `/stop` | Interromper a tarefa |
| `/model` | Escolher modelo e nível de raciocínio |
| `/accounts` | Conectar ou trocar de conta |
| `/usage` | Consultar uso e limites |

Mantenha `.env`, credenciais, chaves e dados de sessão fora do Git.

## Testes

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

Para incluir os testes de integração no Windows, defina `$env:TELECODEAI_CODEX_INTEGRATION='1'` antes do comando. Os testes usam processos locais do Codex, perfis temporários, identidades simuladas e um modelo fictício em loopback. Verificam a fila nativa, a concorrência entre processos e a sequência Desktop → perfil selecionado → VS Code → Desktop com o mesmo ID e os turnos anteriores.
