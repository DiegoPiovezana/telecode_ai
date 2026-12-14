# Consultas de limites no Desktop

> Para conectar contas e usar o painel, siga o [guia de comandos](COMANDOS.md). Este documento descreve a origem dos dados, os limites de segurança e o diagnóstico no PC.

## O que aparece

Cada espaço mostra o [apelido](COMANDOS.md#apelidos) ou **Conta N** e o tipo confirmado pelo Codex. Consulte o endereço completo em `/accounts`. O painel diferencia espaços Pessoal e Business mesmo quando os endereços coincidem. Exemplo fictício em horário local do PC.

```text
Casa · Pessoal
Sessão de limites
5h · 73% disponível · renovação em 1h 15min (03/02 16:00)
Semanal · 41% disponível · renovação em 3d 2h (06/02 16:45)
Resets bancados · 1

Trabalho · Business
Sessão de limites · Só limites
5h · 57% disponível · renovação em 2h (03/02 16:45)
Semanal · 20% disponível · renovação em 6d (09/02 14:45)
Resets bancados · 0
```

- O bot consulta `account/rateLimits/read` do [Codex App Server](https://learn.chatgpt.com/docs/app-server) com `excludeResetCreditDetails=true` e usa o grupo `codex`. As janelas são identificadas pela duração de 300 e 10.080 minutos. O saldo é 100 menos o percentual utilizado, limitado a 0–100%.
- O relógio do PC converte `resetsAt` para data e hora locais. O tempo restante arredonda para o próximo minuto. Um prazo vencido aguarda atualização do servidor.
- A contagem vem de `rateLimitResetCredits.availableCount`. Zero é um valor informado. Dados ausentes aparecem como indisponíveis. O Desktop não oferece resgate de reset.
- As consultas acontecem sob demanda, com até quatro perfis simultâneos e prazo de 25 segundos por consulta. Uma sessão inválida não esconde o resultado das demais. O bot não grava um histórico dos percentuais.
- Sem perfil exclusivo, apenas o espaço já autorizado e identificado no servidor local pode fornecer os próprios limites. Outros espaços pedem cadastro. Quando todos estão conectados, a consulta dispensa o proxy de conversas.

**Sessão de limites** indica o login feito no navegador para este painel. **Servidor de conversas** indica que a leitura veio do proxy local. O horário no cabeçalho permite identificar uma consulta antiga. Se o aplicativo mostrar outro saldo, confira se o usuário e o espaço selecionados são os mesmos. Dois usuários podem acessar o mesmo espaço Business. O bot conserva a origem de cada leitura e não combina saldos.

## Acesso e armazenamento

O usuário pareado inicia o cadastro por um botão temporário no privado. O Windows solicita consentimento antes de abrir o navegador ou copiar o link no PC e novamente antes de publicar o vínculo. O assistente local `--usage-login` oferece a mesma [escolha de navegador ou cópia local](COMANDOS.md#adicionar-uma-conta-a-partir-do-telegram). O retorno OAuth é tratado pelo Codex no próprio computador. Não envie o endereço ao bot.

Cada login usa um `CODEX_HOME` exclusivo em `%LOCALAPPDATA%\TeleCodeAI\usage\profiles` e exige [armazenamento de credenciais pelo sistema operacional](https://learn.chatgpt.com/docs/auth) com `cli_auth_credentials_store="keyring"`. O bot recusa um perfil com `auth.json` ou `config.toml` na raiz e verifica se o servidor abriu a pasta esperada. A confirmação do cadastro exige reabrir a sessão em outro processo e validar a identidade e a cota.

A autorização de leitura é aplicada pelo código do bot. O login do Codex é uma sessão normal do usuário. Proteja o computador e o usuário do Windows. Os dados exibidos no chat passam pelo Telegram. Os relatórios seguem a [permissão de cópia](COMANDOS.md#cópia-de-mensagens).

O índice de limites contém identificadores opacos, e-mails mascarados e tipos. Uma assinatura HMAC liga o índice ao pareamento. A atualização usa um arquivo temporário e substituição atômica. O bot revalida o usuário, o espaço, a sessão e a conta dos limites antes de publicar. O cadastro não chama a seleção de conta do Desktop e não altera a fila das conversas. A autorização adicional em [Contas para conversas](CONVERSAS.md) inclui no índice assinado um identificador da pasta permitida. Reconectar o perfil exige autorizá-lo novamente.

`/lock` e `--unpair` retiram o acesso do bot. Um novo pareamento exige cadastrar os espaços de novo. A revogação do pareamento não encerra as sessões locais nem apaga mensagens já recebidas. Em cancelamento após iniciar o login ou ao substituir um vínculo, o bot tenta desconectar somente o perfil de limites descartado. Uma falha de limpeza gera aviso local. Não execute logout no perfil principal para corrigir um problema do bot.

## Diagnóstico

| Sintoma | Verificação |
| --- | --- |
| O espaço não aparece | Abra `/accounts` e adicione o espaço pretendido. Confira a máscara e o tipo no PC. |
| O bot mostra uma conta diferente da janela do Codex | Com entrada habilitada, `/accounts` marca o perfil escolhido no Telegram. Em leitura indica o servidor local. Confira o espaço antes de confirmar qualquer envio. `/usage` funciona independentemente da seleção da janela. |
| O navegador não abre | Confira o Windows desbloqueado, o diálogo local, Edge ou Chrome e o App Server instalado pelo Codex. Use [configurar_uso.cmd](configurar_uso.cmd) para iniciar diretamente no PC. |
| O cadastro expirou ou há outro em andamento | Volte a `/accounts`. Aguarde o término do cadastro em curso. Existe um intervalo mínimo de 30 segundos entre pedidos de abertura pelo Telegram. |
| Ocorreu falha de login, troca de perfil ou sessão expirada | Use `--usage-check` no PC. Se necessário, reconecte o espaço afetado. Não copie credenciais entre perfis. |
| O índice não passa na validação | Preserve os arquivos e confira o pareamento e as permissões no PC. Não desative a validação nem edite a assinatura. |
| Só uma janela ou a contagem está indisponível | O Codex pode omitir esse campo. Atualize posteriormente. Não trate a ausência como saldo zero. |
