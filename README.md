# TeleCodeAI

No Windows, o modo Desktop abre as conversas originais do Codex no Telegram e permite continuar uma delas por texto, com confirmação. O modo isolado usa um perfil separado para novas tarefas e anexos.

Consulte o [guia de comandos](COMANDOS.md), o [cadastro e diagnóstico de limites](LIMITES.md) e as [orientações para o Codex](AGENTS.md).

## Início no Windows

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
3. Use `/chats` para escolher uma conversa, navegar pelas partes de um turno e abrir turnos anteriores. Use `/refresh` para consultar novamente o turno mais recente. Os botões expiram após dez minutos e o painel mais novo substitui o anterior.
4. Para revogar o acesso, envie `/lock` ou execute `.\.venv\Scripts\python.exe run.py --unpair`. A revogação remove as autorizações de contas do bot. Uma troca de token também exige novo pareamento. Para mudar apenas a conta do Codex, veja [Trocar de conta](#trocar-de-conta).

O vínculo local confere o ID do Telegram, o bot, o usuário do Codex e o workspace. Não compartilhe o perfil do Windows, o arquivo de pareamento nem o perfil do Codex.

## Continuar uma conversa no Desktop

Por padrão o bot permite apenas leitura. Depois de parear, encerre a instância anterior do bot e inicie a entrada de texto para uma pasta específica. Substitua o caminho pelo projeto permitido.

```powershell
.\iniciar_bot.ps1 -Project 'C:\caminho\projeto' -AllowInput
```

Para iniciar no terminal, use `.\.venv\Scripts\python.exe run.py --desktop --project "C:\caminho\projeto" --allow-input`. Mantenha o Codex aberto no PC.

1. No chat privado do bot, envie `/chats` e abra uma conversa. Confira a conta e o título. O botão **Turno anterior** percorre o histórico. Use `/refresh` para ver o turno mais recente e habilitar o envio quando disponível.
2. Digite o texto. O bot só o coloca na fila nativa após a sua confirmação. Se a conta, o workspace, o projeto ou o turno mudar antes de confirmar, reabra a conversa.
3. **Enviar e receber esta resposta** atualiza a confirmação por até 2 min 30 s, apenas com a resposta desse pedido. **Enviar e consultar manualmente** aguarda que você use `/status`. Para respostas longas, use `/refresh` e avance pelas partes do turno.
4. Mantenha a mesma conta ativa até o fim. Se o envio ficar na fila, abra a conversa original no PC e resolva ali eventuais pedidos de aprovação. Se a conexão cair, abra a mesma conversa com `/chats` e consulte `/status`. O bot não repete o envio automaticamente. Se o resultado continuar incerto, confira a fila e o turno no PC antes de encerrar o recibo local. Isso não cancela o pedido no Codex.

O [App Server](https://learn.chatgpt.com/docs/app-server) é consultado pelo proxy local. O bot solicita os itens completos de cada turno (`itemsView=full`) e encaminha apenas o novo texto por `thread/queue/add`, com o ID original da conversa. A fila é experimental. O proxy pode indicar `notLoaded` enquanto outro processo mantém a conversa aberta. Para continuar uma conversa, o bot não cria outra sessão, não reescreve o histórico, não produz resumos e não controla a compactação interna do Codex.

O texto que você abre ou recebe passa pelo Telegram. O bot divide mensagens longas em partes, mantém anexos, raciocínio e saídas de ferramentas no PC e bloqueia alguns padrões de credenciais. Essa filtragem é incompleta. Não abra conversas confidenciais no Telegram. Não há espelhamento automático de outras conversas. Os recibos em `data/desktop-queue.sqlite` guardam identificadores opacos e o estado do envio, sem o texto das mensagens.

## Limites de várias contas

No Telegram privado, envie `/usage` ou `/quota`. Toque em **Adicionar conta no PC**, autorize no computador, escolha o espaço no login oficial e confirme a máscara e o tipo no Windows. Repita para cada espaço. Você também pode abrir [configurar_uso.cmd](configurar_uso.cmd) diretamente no PC. A opção **Atualizar limites** consulta o saldo disponível de 5h e semanal, os horários de renovação e os resets bancados. A consulta preserva a conta do Desktop e a conversa aberta.

As sessões de limites usam perfis separados do Codex com o cofre do Windows. O botão não concede acesso a conversas. Para conferir localmente execute `.\.venv\Scripts\python.exe run.py --usage-check`. Veja os [comandos e as etapas de login](COMANDOS.md) e as [proteções e limitações](LIMITES.md).

## Trocar de conta

No modo Desktop, `/accounts` lista cada espaço autorizado com o e-mail parcialmente oculto e o tipo, como **Pessoal** ou **Business**. O ✅ indica o espaço ativo no servidor local de conversas. A janela do Codex pode mostrar outro espaço. Os perfis marcados **Só limites** não autorizam o acesso ao histórico. O painel informa separadamente se o bot já usa essa conta ou aguarda confirmação. Toque em **Verificar conta** para atualizar a lista.

Se o mesmo e-mail tiver um espaço Pessoal e outro Business, autorize cada um no PC. Cada combinação de usuário e espaço recebe um número próprio. O bot usa os [tipos de plano do Codex](https://github.com/openai/codex/blob/rust-v0.177.4/codex-rs/protocol/src/account.rs#L10-L52) e, quando disponível, o tipo do espaço selecionado. A lista, o histórico e a confirmação de envio mostram o tipo sem divulgar o nome da organização.

Para a lista, o bot salva a máscara e o tipo de cada espaço autorizado. O espaço ativo usa os dados atuais do Codex. Os demais mostram o último tipo confirmado no cadastro local. Se faltarem dados, o menu indica **Tipo indisponível** ou **E-mail indisponível**. Para atualizar um cadastro antigo, selecione o espaço no PC e execute [registrar_conta.cmd](registrar_conta.cmd) novamente sem refazer o pareamento.

1. Confira `/status` e conclua os envios pendentes antes de mudar de conta. Para manter a referência à conversa, deixe-a selecionada no Telegram.
2. Selecione a outra conta no Codex do PC. Na primeira vez para cada combinação de login e workspace, abra [registrar_conta.cmd](registrar_conta.cmd) e digite `AUTORIZAR` somente se os dados apresentados corresponderem à sua escolha. Se o servidor local continuar na conta anterior, cancele. Nunca informe senha ou token ao bot.
3. No Telegram, abra `/accounts`, toque em **Verificar conta** e confirme o número da conta que o PC mostrou. A troca descarta rascunhos. Toque em **Verificar conversa original** para reabrir a mesma conversa, se disponível. Para voltar à primeira conta repita a seleção no PC e a confirmação no Telegram.

Na [versão 0.177.4 do Codex](https://github.com/openai/codex/blob/rust-v0.177.4/codex-rs/app-server/src/request_processors/account_processor/workspace_switching.rs#L14-L94), o servidor expõe a sessão ativa. A mudança de login acontece no PC. A conversa precisa aparecer na listagem do Codex para o login atual e o projeto autorizado. Se estiver indisponível, volte à conta de origem. O bot nunca copia credenciais ou conversas entre contas. A listagem local pode incluir históricos de contas diferentes, por isso confira o contexto antes de continuar em outro workspace.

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

Para incluir o teste de integração no Windows, defina `$env:TELECODEAI_CODEX_INTEGRATION='1'` antes do comando. Ele usa dois processos locais do Codex, perfil temporário, identidades simuladas e um modelo fictício em loopback. Verifica o ID da conversa, a presença do texto anterior na requisição seguinte e a resposta associada ao pedido, sem usar uma conta do Telegram.
