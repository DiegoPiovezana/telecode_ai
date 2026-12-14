# TeleCodeAI · instruções para agentes

> Comece pelos [comandos](COMANDOS.md). Para limites e autenticação consulte [LIMITES.md](LIMITES.md). Para sincronização leia [Continuar uma conversa](README.md#continuar-uma-conversa-no-desktop).

## Onde trabalhar

- `run.py` seleciona o modo e executa comandos locais. `bot/access.py` valida o proprietário e o chat privado antes de qualquer comando.
- Desktop usa `bot/desktop.py`, `core/desktop.py`, `core/desktop_profiles.py`, `core/desktop_rpc.py` e `core/desktop_outbox.py`. Mantenha o ID da conversa original, a paginação integral do texto, a confirmação do envio e o recibo de recuperação.
- Limites usam `bot/desktop_usage.py` e `core/desktop_usage.py`. Perfis e transporte ficam em `core/usage_profiles.py` e `core/usage_rpc.py`. Um cadastro para limites não autoriza conversas.
- O modo isolado tem outros handlers em `bot/tg_bot.py` e `bot/handlers/`. Não reutilize o gerenciador de logins isolado no Desktop.
- O servidor local e a janela do Codex podem indicar espaços diferentes. Valide usuário e espaço antes e depois das consultas. E-mail e tipo são rótulos de exibição.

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
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_desktop*.py'
$env:TELECODEAI_CODEX_INTEGRATION = '1'
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
git diff --check
```

O teste de integração usa processos do Codex com perfil temporário e modelo local simulado. Confira falhas e testes ignorados. Para uma verificação real autorizada, use outro terminal sem as variáveis de teste e `run.py --usage-check`. Não publique mensagens de teste em chats reais.
