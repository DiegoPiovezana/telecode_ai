# Telegram + Codex CLI

Controle o Codex CLI pelo Telegram: envie tarefas, fotos e áudios, acompanhe respostas, retome conversas e troque de projeto ou conta.

## Como executar

No Windows, com Python e Codex CLI instalados:

```powershell
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python run.py
```

Preencha `TELEGRAM_BOT_TOKEN` no `.env` com o token do [BotFather](https://t.me/BotFather). Depois, abra o bot no Telegram e envie `/start`. O acesso é restrito a `@akewin`; use `/unlock` com a chave local quando solicitado.

O bot mantém o perfil do Codex separado em `data/codex-home/`. Use `/login` para conectar uma conta ChatGPT. Também é possível iniciar pelo arquivo `iniciar_bot.ps1`.

O seletor consulta o catálogo da conta a cada abertura, incluindo os níveis de raciocínio retornados pelo servidor. Se a sessão não permitir essa consulta, usa todas as páginas de `model/list` do Codex e informa a origem no menu. Mantenha o Codex atualizado: versões antigas podem retornar um catálogo sem os lançamentos recentes. Para usar uma instalação específica, configure `BOT_CODEX_BIN` no `.env` com o caminho do executável `codex.exe`.

## Comandos principais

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

As tarefas têm acesso total aos arquivos e à rede da máquina, sem confirmação de execução. Mantenha `.env`, credenciais, chaves e dados de sessão fora do Git.

## Testes

```powershell
python -m unittest discover -s tests
```
