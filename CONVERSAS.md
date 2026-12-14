# Escolher a conta da conversa pelo Telegram

> Para continuar uma conversa original do Codex, use o bot Desktop pareado com uma pasta e `--allow-input`. Consulte [preparação](README.md#continuar-uma-conversa-no-desktop) e [todos os comandos](COMANDOS.md). A escolha do Telegram não altera a conta ativa do aplicativo.

## Primeiro acesso

1. No chat privado do bot, abra `/accounts`. Se a conta não estiver listada, use `/usage` → **Adicionar conta no PC** e conclua o [login local](COMANDOS.md#adicionar-uma-conta-a-partir-do-telegram).
2. Toque em **Autorizar Conta N no PC**. No computador, confira a máscara, o tipo de espaço e o caminho do projeto. Só aceite se puder compartilhar o conteúdo das conversas desse projeto com o espaço escolhido. A pergunta do Windows expira em 90 segundos.
3. Volte a `/accounts` e toque em **Usar Conta N**. O ✅ passa a indicar a conta de execução do Telegram. O nome da conta do servidor local de leitura e a conta da janela do Desktop podem ser diferentes.
4. Abra `/chats` e escolha a conversa pelo título. Se você já a tinha selecionado, **Verificar conversa original** confere o ID, a árvore da sessão e o provedor. Se a conversa não aparecer, confira o projeto e a conta original.

## Para enviar

1. Aguarde o fim do trabalho no PC. Feche o aplicativo Codex e a extensão Codex do VS Code, inclusive em outras janelas. Você pode sair do aplicativo sem fazer logout. Mantenha o PC ligado e o bot em execução. Não abra essa conversa em terminal, extensão, outro cliente ou automação durante o envio.
2. Envie `/refresh` para ver o último turno. **Turno anterior** serve para leitura. Volte ao turno recente antes de escrever.
3. Digite o texto. Confira a conta, o tipo, o título e o projeto. Se o destino estiver errado, cancele. O envio poderá levar o contexto original, inclusive conteúdo anterior, para outra conta ou organização.
4. Escolha **Enviar e receber esta resposta** ou **Enviar e consultar manualmente**. O acompanhamento automático dura até 2 min 30 s. Use `/status` depois disso. O tempo máximo de execução do bot é de 15 minutos.
5. Após a resposta ou a conclusão confirmada em `/status`, reabra a mesma conversa no PC. Quando voltar do PC para o Telegram, termine o turno, feche os editores e use `/refresh`.

Para alternar, termine o envio anterior, escolha outra conta autorizada em `/accounts` e use **Verificar conversa original**. Rascunhos anteriores à seleção são descartados. O bot não escolhe outra conta se faltar cota, houver recusa do Codex ou a sessão expirar.

## Permissões

| Ação | Efeito |
| --- | --- |
| Cadastrar pelo `/usage` | Cria um perfil para cotas. Não habilita envios. |
| Autorizar no PC pelo `/accounts` | Permite usar o perfil nas conversas da pasta indicada. Outra pasta exige nova confirmação. |
| Escolher a conta | Vale para os próximos envios do Telegram até mudar de conta, revogar ou reiniciar o bot. |
| Revogar conversas no PC | Retira a autorização do perfil para esse projeto, mantendo a consulta de limites. |
| Reconectar um perfil | Substitui a sessão de limites daquele usuário e espaço. Autorize conversas de novo. |
| `/lock` | Revoga o pareamento e interrompe o executor do bot. Não desfaz um envio já aceito nem apaga mensagens no Telegram. |

Use o chat privado apenas para conteúdo apropriado ao Telegram. Não envie chaves, segredos ou material que não possa circular no espaço de destino. O login usa o cofre do Windows. A confirmação local é independente da aprovação de cada mensagem.

## Recuperação

- **Editor aberto** — feche o Desktop e a extensão, aguarde os processos terminarem e use `/refresh`. Se o servidor local mantiver a conversa carregada, conclua ou feche essa sessão no PC. O bot não encerra os aplicativos do usuário.
- **Outra sessão, projeto, provedor ou histórico incompatível** — o envio é recusado. Confira a pasta autorizada e volte ao perfil original. O bot não cria uma cópia para contornar a recusa.
- **Sem confirmação do envio** — não repita o texto. Use `/status`. Após reiniciar, selecione a mesma conta e a mesma conversa para consultar o recibo. Se o resultado continuar incerto, confira o turno original antes de encerrar o recibo no botão de revisão.
- **Saldo insuficiente ou sessão inválida** — consulte `/usage`. Escolha outra conta autorizada ou reconecte a anterior e autorize as conversas pelo PC.

## Como a sincronização funciona

O [App Server do Codex](https://learn.chatgpt.com/docs/app-server) permite retomar uma conversa armazenada por ID. Na versão testada, 0.177.4, o pedido de fila `thread/queue/add` não define o usuário de execução. Outro cliente pode consumir essa fila. O bot usa `thread/resume` e `turn/start` no processo do perfil escolhido. `CODEX_HOME` aponta para a sessão autorizada. `CODEX_SQLITE_HOME` aponta para o armazenamento nativo do PC. O bot não modifica diretamente a base de conversas nem edita arquivos de histórico.

O fluxo exige conversa paginada, arquivo local original, provedor OpenAI, mesmo projeto e último turno concluído. Ele verifica usuário, espaço, sessão, cota, pasta, ID, fila e revisão. A execução é de texto, em leitura, sem ambiente local para ferramentas. Use o Desktop para edições, comandos e aprovações. O bot não envia resumos ou histórico reconstruído. O Codex controla sua própria janela de contexto e pode fazer compactação interna.

Há uma limitação de concorrência. Um segundo processo pode ver turnos novos no armazenamento e ainda manter contexto antigo em memória. O bot verifica editores do Windows e conversas carregadas no servidor local, serializa envios e acompanha somente o turno confirmado. A detecção não é uma trava universal sobre outros clientes. Mantenha a conversa fechada nos demais clientes até o fim.

A integração em [test_conversation_integration.py](tests/test_conversation_integration.py) usa dois perfis temporários e um modelo em loopback. Ela verifica três turnos com o mesmo ID, o conteúdo anterior na próxima requisição, um arquivo de histórico e o recibo do Telegram. Os [testes de permissões](tests/test_conversation_accounts.py) simulam credenciais, consentimento, recusas, alterações do histórico e falhas de entrega.
