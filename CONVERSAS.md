# Escolher a conta da conversa pelo Telegram

> Para continuar uma conversa original do Codex, use o bot Desktop pareado com uma pasta e `--allow-input`. Consulte [preparação](README.md#continuar-uma-conversa-no-desktop) e [todos os comandos](COMANDOS.md). A escolha do Telegram não altera a conta ativa do aplicativo.

## Primeiro acesso

1. No chat privado do bot, abra `/accounts`. Se a conta não estiver listada, use `/usage` → **Adicionar conta no PC** e conclua o [login local](COMANDOS.md#adicionar-uma-conta-a-partir-do-telegram).
2. Toque em **Autorizar Conta N no PC**. No computador, confira a máscara, o tipo de espaço e o caminho do projeto. Só aceite se puder compartilhar o conteúdo das conversas desse projeto com o espaço escolhido. A pergunta do Windows expira em 90 segundos.
3. Volte a `/accounts` e toque em **Usar Conta N**. O ✅ passa a indicar a conta de execução do Telegram. O nome da conta do servidor local de leitura e a conta da janela do Desktop podem ser diferentes.
4. Abra `/chats` e escolha a conversa pelo título. Se você já a tinha selecionado, **Verificar conversa original** confere o ID, a árvore da sessão e o provedor. Se a conversa não aparecer, confira o projeto e a conta original.

## Como continuar a conversa aberta

Se o cabeçalho mostrar **Leitura**, a conta exibida identifica o servidor que abriu o histórico. Para enviar, toque em **Escolher conta de envio**. Se aparecer **Autorizar Conta N no PC**, conclua a autorização e abra `/accounts` novamente. Toque em **Usar Conta N** e depois em **Verificar conversa original**. Confira o título da conversa e a linha **Envio** com a conta e o tipo de espaço escolhidos.

| Indicador no último turno | Próximo passo |
| --- | --- |
| 🟢 Disponível | A conversa estava livre na consulta. Com **Envio** e a conta correta, digite a mensagem no chat privado do bot e confirme o destino. |
| 🔒 Em uso no PC | Termine o turno e saia dessa conversa no Desktop, na extensão ou no terminal que a mantém aberta. Os aplicativos podem continuar abertos em outras conversas. Aguarde e toque em **Atualizar disponibilidade**. |
| ⚪ Disponibilidade não confirmada | A leitura continua disponível. Confira o estado e o histórico original no PC e use `/refresh` antes de digitar. |

O indicador é uma consulta pontual ao abrir ou atualizar o último turno. Ele leva em conta o estado, a fila e a trava nativa da conversa. A consulta não retoma a conversa, não reserva o envio e não cria vínculos no perfil. O bot confere novamente a exclusividade na confirmação. Uma mudança de conta, de turno ou de ocupação pode impedir o envio mesmo depois de um indicador verde.

## Para enviar

1. Deixe o PC ligado com o bot em execução. Conclua o trabalho na conversa escolhida e libere-a no PC, inclusive em terminais e automações. O Codex Desktop e o VS Code podem continuar abertos em outras conversas. Trocar de aba pode deixar a anterior carregada por algum tempo.
2. Envie `/refresh` para ver o último turno. **Turno anterior** serve para leitura. Volte ao turno recente antes de escrever.
3. Digite o texto. Confira a conta, o tipo, o título e o projeto. Se o destino estiver errado, cancele. O envio poderá levar o contexto original, inclusive conteúdo anterior, para outra conta ou organização.
4. Escolha **Enviar e receber esta resposta** ou **Enviar e consultar manualmente**. O acompanhamento automático dura até 2 min 30 s. Use `/status` depois disso. O tempo máximo de execução do bot é de 15 minutos.
5. Após a resposta ou a conclusão confirmada em `/status`, retome a mesma conversa no PC. Quando voltar do PC para o Telegram, termine o turno, libere a conversa e use `/refresh`.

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

- **Conversa em uso** — nada foi enviado. Libere a conversa nos clientes que ainda a mantêm carregada e aguarde. Toque em **Atualizar conversa** ou use `/refresh`, confira o último turno e envie o texto de novo. Para continuar em outro assunto, toque em **Escolher outra conversa**. O bot não desconecta outros clientes nem repete a confirmação.
- **Versão ou trava não confirmada** — os envios ficam bloqueados até a verificação da instalação no PC. A consulta do histórico continua disponível. Não apague arquivos de trava nem crie vínculos manualmente. Se um perfil antigo tiver sua própria pasta de travas, o bot a preserva. Depois de concluir as operações, reconecte o perfil em `/usage` e autorize o novo cadastro para conversas em `/accounts`.
- **Outra sessão, projeto, provedor ou histórico incompatível** — o envio é recusado. Confira a pasta autorizada e volte ao perfil original. O bot não cria uma cópia para contornar a recusa.
- **Sem confirmação do envio** — não repita o texto. Use `/status`. Após reiniciar, selecione a mesma conta e a mesma conversa para consultar o recibo. Se o resultado continuar incerto, confira o turno original antes de encerrar o recibo no botão de revisão.
- **Saldo insuficiente ou sessão inválida** — consulte `/usage`. Escolha outra conta autorizada ou reconecte a anterior e autorize as conversas pelo PC.

## Como a sincronização funciona

O [App Server do Codex](https://learn.chatgpt.com/docs/app-server) permite retomar uma conversa armazenada por ID. Na versão testada, 0.177.4, o pedido de fila `thread/queue/add` não define o usuário de execução. Outro cliente pode consumir essa fila. O bot usa `thread/resume` e `turn/start` no processo do perfil escolhido. `CODEX_HOME` aponta para a sessão autorizada. `CODEX_SQLITE_HOME` aponta para o armazenamento nativo do PC. O bot não modifica diretamente a base de conversas nem edita arquivos de histórico.

O fluxo exige conversa paginada, arquivo local original, provedor OpenAI, mesmo projeto e último turno concluído. Ele verifica usuário, espaço, sessão, cota, pasta, ID, fila e revisão. A execução é de texto, em leitura, sem ambiente local para ferramentas. Use o Desktop para edições, comandos e aprovações. O bot não envia resumos ou histórico reconstruído. O Codex controla sua própria janela de contexto e pode fazer compactação interna.

## Bloqueio por conversa

O histórico pode aparecer atualizado enquanto outro processo mantém contexto anterior em memória. Por isso o bot usa o [bloqueio nativo do Codex](https://github.com/openai/codex/blob/rust-v0.177.4/codex-rs/rollout/src/writer_lock.rs) para que só um processo por vez possa escrever no mesmo ID. Na primeira tentativa de envio autorizada, o bot cria no perfil selecionado uma junção do Windows apenas para a pasta `thread-writer-locks` do Codex local. Ela permanece no perfil e não inclui autenticação, configuração nem sessões. Consultar limites, escolher a conta e ler o histórico não criam o vínculo.

Na [retomada](https://github.com/openai/codex/blob/rust-v0.177.4/codex-rs/thread-store/src/local/live_writer.rs#L89-L100), o próprio App Server adquire a trava antes de carregar o contexto. O bot confere a pasta e o bloqueio efetivo do arquivo da conversa após a retomada, imediatamente antes do envio e durante o acompanhamento. O processo do perfil encerra ao fim da execução. Os recibos evitam repetir um pedido sem confirmação. O bot mantém um envio por vez e permite que os editores trabalhem nas demais conversas.

O mecanismo é interno ao Codex. A validação em [conversation_lock.py](core/conversation_lock.py) reconhece os executáveis Windows x64 testados das versões 0.177.1, 0.177.3 e 0.177.4 pelo SHA-256. A primeira conferência pode levar até 2 min 30 s quando há várias instalações no PC. O bot reaproveita os resultados enquanto os arquivos permanecem iguais. Se o tempo acabar, o pedido é recusado antes da retomada. Use clientes locais no mesmo perfil padrão do Windows. Não aponte outros perfis para o mesmo índice com pastas de travas independentes. Clientes personalizados, gravações externas e outros computadores estão fora dessa proteção.

A [integração](tests/test_conversation_integration.py) mantém processos locais em outras conversas, verifica a sequência Desktop → Telegram → VS Code → Desktop, confere o contexto recebido pelo modelo simulado e disputa a retomada do mesmo ID. Os testes de [travas](tests/test_conversation_lock.py) e [permissões](tests/test_conversation_accounts.py) cobrem desvios de pasta, exclusividade, consentimento, troca de identidade, recibos e falhas.
