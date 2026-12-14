# Grupo privado com tópicos

> Disponível no modo Desktop com projeto e envio habilitados. Cada tópico aponta para uma conversa original do Codex e uma conta de envio autorizada. A administração e os alertas do Desktop continuam no privado. Consulte também os [comandos](COMANDOS.md) e as [travas de conversa](CONVERSAS.md#bloqueio-por-conversa).

## Autorizar o grupo

1. Crie um grupo privado exclusivo para você e o bot, habilite **Tópicos** e mantenha o grupo sem nome público, localização ou canal vinculado. Você precisa ser o proprietário. Não adicione terceiros, não compartilhe links de convite e revogue convites anteriores.
2. Adicione o bot como administrador com **Gerenciar tópicos** e **Fixar mensagens**. Se o Telegram impedir a adição, confira a opção de permitir grupos no BotFather. Pode manter o modo de privacidade ligado. [Permissões de tópicos](https://core.telegram.org/bots/api#createforumtopic) e [mensagens entregues a administradores](https://core.telegram.org/bots/faq#what-messages-will-my-bot-get).
3. No **Geral**, envie `/vincular` pela sua conta pareada, sem o modo de administrador anônimo. O bot envia a solicitação ao seu chat privado.
4. Em até cinco minutos, abra `/topicos` no privado. Confira o grupo, toque em **Autorizar no PC** e confirme no Windows em até 90 segundos. Confira nome, identificador e projeto. Recusar ou deixar expirar mantém o acesso bloqueado.

## Criar ou vincular um tópico

1. No privado, escolha o perfil de envio em `/accounts`. Conceda a permissão do projeto no PC se necessário. Em `/chats`, abra o histórico original na conta escolhida.
2. Toque em **Criar ou vincular tópico** ou abra `/topicos`.
3. Escolha **Criar tópico da conversa** e confira o título e a conta. Ao confirmar, o bot cria o tópico com o nome da sessão e fixa os saldos de 5h e semanal com um botão. O título é ajustado ao limite do Telegram. Uma mudança posterior de título no PC atualiza o fixado na leitura, sem renomear o tópico.
4. Para aproveitar um tópico que você criou, envie `/vincular` dentro dele antes de abrir `/topicos` no privado. Selecione **Vincular ao tópico** e confirme. O Geral fica fora dos vínculos. Se a criação der erro ou demorar, confira o grupo e o painel antes de repetir. Se o tópico já existir sem vínculo, use esse mesmo procedimento.

O vínculo usa o identificador e a árvore da conversa, inclusive quando duas sessões têm nomes iguais. O bot não cria cópia da conversa nem resume o contexto. Há um grupo por pareamento vinculado ao projeto e até 32 tópicos, com um único tópico por conversa. Para trocar a conta de apenas um tópico, selecione o novo perfil em `/accounts`, reabra a mesma conversa e use **Atualizar conta do tópico** em `/topicos`. A troca automática do chat privado não muda os perfis dos tópicos.

## Conversar no grupo

- Abra o fixado ou envie `/refresh` ou `/history` para consultar o turno atual. Use os botões de paginação para ler as demais partes e os turnos anteriores. O bot publica o histórico somente sob demanda.
- Envie texto e confira a mensagem respondida, a conta e a conversa antes de tocar em **Enviar**. O grupo aceita uma confirmação por tópico, válida por até dez minutos. Uma nova mensagem de texto nesse tópico substitui o rascunho. Texto encaminhado e comandos administrativos são ignorados.
- Use `/status` para ver o envio e os limites da conta. A resposta volta para o mesmo tópico. Em caso de dúvida, confira `/status` e `/refresh` antes de repetir um pedido. O executor e os recibos são comuns a todos os tópicos e ao privado. Aguarde a conclusão de um envio antes de começar outro.
- Para liberar uma conversa ocupada, gerenciar perfis ou revisar um recibo, abra a mesma conta e conversa no privado. O Desktop e o VS Code podem permanecer abertos. O bot não troca a conta ativa do Desktop.
- O fixado é atualizado na consulta, na troca de conta do tópico e após a resposta. `/usage` no privado reaproveita os saldos nos tópicos já abertos desde a inicialização. Após reiniciar, o primeiro acesso revalida a conta e a sessão original. Desativar a retomada em **Permissões** apaga os vínculos de tópicos salvos em disco e os mantém na memória até o encerramento. Confirmações não são restauradas.

## Privacidade e revogação

O bot confere o grupo, o dono, a quantidade de membros e as permissões ao acessar o tópico e antes de publicar, retomar e enviar. Uma falha de verificação bloqueia a operação. Ao detectar participantes extras ou perda das condições de acesso, o bot desfaz o vínculo. Para voltar, corrija a configuração e autorize o grupo novamente. Uma tarefa já iniciada pode terminar no Codex. Confira o resultado no PC se a entrega for bloqueada.

A verificação e a publicação são chamadas separadas da API. Uma entrada simultânea ou o acesso posterior ao histórico podem expor conteúdo. Um administrador recebe mensagens do grupo. O bot protege as próprias mensagens contra encaminhamento, mas não controla as mensagens dos participantes, capturas de tela ou o histórico visível a futuros membros. Evite conteúdo sensível e mantenha o grupo exclusivo.

Em `/topicos`, remova um vínculo individual ou o grupo inteiro com confirmação. `/lock` no privado revoga o pareamento. As mensagens e os fixados anteriores ficam no Telegram. Apague-os manualmente se necessário antes de compartilhar o grupo. O arquivo de preferências assinado guarda identificadores, provas de conta e sessão e referências dos fixados. Rascunhos, títulos e textos não são gravados nesse arquivo.
