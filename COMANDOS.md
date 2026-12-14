# Comandos do TeleCodeAI

> Use o chat privado com o bot pareado. O modo Desktop é o padrão. Confira [como instalar e parear](README.md#início-no-windows) e [como funcionam os perfis de limites](LIMITES.md).

## Telegram no modo Desktop

| Comando | O que faz |
| --- | --- |
| `/id` | Mostra seu ID e o botão de cópia para parear no PC. |
| `/start`, `/menu` | Abre o menu principal com Conversas, Contas, Limites e Ajuda. |
| `/chats` | Abre o submenu de conversas originais do projeto. |
| `/help` | Mostra os atalhos do Desktop. |
| `/refresh`, `/history` | Reabre o turno mais recente e atualiza o [indicador de disponibilidade](CONVERSAS.md#como-continuar-a-conversa-aberta). |
| **🔓 Liberar conversa do PC** | Aparece no último turno concluído quando há uma trava. Confirme para acompanhar a liberação e conferir o histórico. Se a trava persistir, use a [liberação assistida](CONVERSAS.md#liberar-conversa-do-pc). |
| `/status` | Verifica o envio confirmado na conversa selecionada. Confira antes de reenviar. |
| `/accounts` | Adiciona contas e gerencia apelidos. Com entrada habilitada também permite autorizar, selecionar ou revogar o perfil por projeto. Em leitura, mostra a conta do servidor local. |
| `/usage`, `/quota` | Consulta os espaços em paralelo. Exibe o percentual restante de 5h e semanal, o tempo até cada renovação, a data e a hora no PC e a quantidade de resets bancados. |
| `/lock` | Revoga o pareamento e interrompe o acesso pelo Telegram. Para retomar, pareie no PC e autorize de novo os espaços desejados. |

Com a entrada habilitada, siga o [passo a passo para conversar](CONVERSAS.md). Se o painel exibir **Leitura**, toque em **Escolher conta de envio** ou use `/accounts`. Autorize o perfil no PC se necessário, toque em **Usar Conta N** e volte por **Verificar conversa original**. Desktop e VS Code podem ficar abertos em outras conversas. Se a escolhida estiver em uso no PC, aguarde a liberação e toque em **Atualizar conversa** ou use `/refresh`. Confira o último turno antes de enviar o texto de novo. O bot não tenta reenviar automaticamente.

## Menu e mensagem fixada

Digite `/` para ver as sugestões no chat privado pareado. Abra `/menu` e toque em **💬 Conversas**. Quando você abre um histórico, o bot fixa uma mensagem protegida com o título e atalhos para atualizar, consultar o envio, trocar de conversa, trocar de conta ou voltar ao menu. As respostas e as confirmações ficam fora do fixado.

Ao trocar de conversa, o bot atualiza a mesma mensagem. Ao reiniciar, ele volta a pedir a seleção da conta e da conversa. Se o Telegram recusar a fixação, os comandos continuam funcionando. Ao revogar o pareamento, o bot solicita a remoção das sugestões privadas e desafixa somente a própria mensagem.

Os atalhos principais funcionam sem temporizador. Durante a execução do bot, os botões de leitura dos últimos 32 painéis podem ser usados por até 24 horas com o mesmo pareamento, projeto e sessão. O bot confere novamente o acesso e o histórico. Botões antigos que perderam a referência oferecem uma volta ao menu. Envios, cadastros e mudanças de permissão exigem o painel atual, de uso único, com validade máxima de 10 minutos. A [liberação de conversa](CONVERSAS.md#liberar-conversa-do-pc) possui prazos menores.

### Apelidos

Em `/accounts`, toque em **✏️ Apelidos**, escolha a conta pela máscara e pelo tipo e digite o nome em até 5 minutos. Por exemplo, use **Casa** e **Trabalho**. Comece com uma letra e use até 20 caracteres, incluindo espaços, hífen e sublinhado. Para voltar à identificação numérica, selecione a conta e toque em **Remover apelido**.

O apelido identifica o usuário e o espaço juntos. Duas contas com o mesmo e-mail podem ter apelidos distintos. Os nomes ficam no PC e sobrevivem ao reinício do bot. Um novo pareamento começa com preferências novas. O nome não altera a identidade ou os direitos da conta.

A consulta de limites não muda a conversa, o destino de envio ou a conta do Codex. O botão **📊 Limites** aparece no menu principal e em **Contas**.

## Adicionar uma conta a partir do Telegram

1. Abra `/accounts` e toque em **➕ Adicionar conta**. O pedido vale apenas para limites.
2. No computador, aceite a solicitação em até 90 segundos. Se você não iniciou o pedido, recuse.
3. No navegador privado aberto pelo Codex, faça o login oficial, escolha **Pessoal** ou **Business** e aguarde a confirmação. Feche a janela privada antes de iniciar outro cadastro.
4. Confira a máscara e o tipo de espaço na segunda janela do Windows. Confirme em até 90 segundos para permitir que o Telegram pareado consulte os limites.
5. Toque em **👤 Contas** para conferir o novo cadastro. Para o mesmo e-mail com dois espaços, repita o processo uma vez para cada espaço. Para outro usuário do mesmo espaço Business, faça um novo login com esse usuário. As duas cotas ficam separadas. Reconectar a mesma combinação de usuário e espaço substitui a sessão correspondente e exige autorizar as conversas novamente.

O login deve terminar em menos de 10 minutos. Se o botão expirar, abra `/accounts` novamente. Nunca cole senha, URL de retorno, chave ou código no Telegram.

**Só limites** indica que o bot não ganhou acesso às conversas desse espaço pelo cadastro. Para autorizar conversas, siga [Trocar de conta](README.md#trocar-de-conta). No modo de envio, o ✅ indica a seleção do Telegram. No modo de leitura, indica o servidor local. A janela do aplicativo pode usar outra conta.

## Comandos no PC

Execute na raiz do projeto com o ambiente preparado. Os comandos de cadastro e diagnóstico terminam sem iniciar outra instância do bot.

| PowerShell | Finalidade |
| --- | --- |
| `.\.venv\Scripts\python.exe run.py --pair` | Parear o proprietário do Telegram com o login de conversas do PC. Um novo pareamento invalida os vínculos anteriores. |
| `.\.venv\Scripts\python.exe run.py --register-account` | Autorizar a leitura do login do servidor local. Para escolher um executor, use `/accounts`. Também disponível em [registrar_conta.cmd](registrar_conta.cmd). |
| `.\.venv\Scripts\python.exe run.py --usage-login` | Conectar um espaço diretamente no PC. Também disponível em [configurar_uso.cmd](configurar_uso.cmd). |
| `.\.venv\Scripts\python.exe run.py --usage-check` | Ver o relatório no console, sem publicar no Telegram. |
| `.\.venv\Scripts\python.exe run.py --unpair` | Revogar o pareamento localmente. |
| `.\.venv\Scripts\python.exe run.py --desktop` | Iniciar em leitura. Adicione `--project "C:\projeto"` para filtrar a pasta. |
| `.\iniciar_bot.ps1 -Project 'C:\projeto' -AllowInput` | Iniciar em segundo plano com envio de texto por conta e confirmação para essa pasta. |
| `.\iniciar_bot.ps1 -CheckOnly` | Verificar se há um processo do bot. |

## Modo isolado

O comando `.\.venv\Scripts\python.exe run.py --isolated` inicia o perfil separado. Encerre a outra instância antes de usá-lo. Esse modo tem seus próprios logins e conversas.

| Comandos | Finalidade |
| --- | --- |
| `/start`, `/help`, `/id`, `/lock` | Menu, ajuda, ID e revogação. |
| `/login`, `/cancel_login`, `/accounts` | Login, cancelamento e gerenciamento de sessões do perfil isolado. |
| `/usage`, `/quota`, `/bankedreset` | Consultar cotas e, pelo último comando, gerenciar uma renovação guardada. O Desktop só permite consulta. |
| `/projects`, `/cd` | Selecionar o projeto. |
| `/new`, `/resume`, `/chats`, `/sessions`, `/active` | Criar, retomar ou alternar conversas. |
| `/draft`, `/send`, `/voice` | Preparar texto, anexos e áudio. |
| `/model`, `/queue`, `/steer`, `/stop`, `/cancel` | Escolher o modelo, gerenciar a fila, orientar ou interromper uma tarefa. |
