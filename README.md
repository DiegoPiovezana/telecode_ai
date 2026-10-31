# 🤖 Telegram Codex Bridge (`tg-chat-conn`)

Connect and control **OpenAI Codex CLI** directly from your phone via **Telegram**!

With this bridge, you can view responses, send prompts, answer Codex questions, approve command executions, switch OpenAI accounts without losing chats/tasks, inspect quota/rate-limits, and select projects—all from your mobile Telegram chat.

---

## ✨ Features

- 📱 **Full Mobile Chat & Coding**:
  - Send instructions, tasks, and questions to Codex CLI from your phone.
  - Real-time streamed responses directly into Telegram messages.
  - Attach photos or screenshots from your phone to instruct Codex visually.
- ⚡ **Interactive Approvals**:
  - When Codex asks for permission to execute a shell command or apply a file patch, you receive an alert with `[✅ Approve]` and `[❌ Reject]` buttons on Telegram.
  - When Codex asks multiple-choice questions, interactive option buttons appear for instant replies.
- 🔄 **Account Switching & Mobile OAuth**:
  - Seamlessly switch between multiple OpenAI/ChatGPT accounts without losing your chats, tasks, or session history.
  - Use `/login` to generate both direct OpenAI OAuth and ChatGPT Desktop Auth links.
  - When the phone browser redirects to `http://127.0.0.1:1455/auth/callback?code=...`, simply copy and paste the URL (or code) into the Telegram chat.
  - The bridge automatically forwards the callback to the local PC listener, completes the OAuth exchange, and stores the account in your switch vault.
  - Switch accounts instantly at any time via `/accounts` or the account menu.
- 📊 **Quota & Usage Tracking (`/usage`)**:
  - View current rate limit windows (e.g. 5-hour limit, weekly window, reset time).
  - Check subscription plan (`PLUS`, `PRO`, `TEAM`, etc.).
  - Query local turn statistics from SQLite (`~/.codex/thread_history_1.sqlite`): turns today, past 24h, total recorded turns, and success rates.
- 📁 **Project Management (`/projects` & `/cd`)**:
  - Automatically discovers projects in `C:\DEV` and workspace directories.
  - Switch the active project directory with one tap.
  - Interactive directory browser to navigate folders directly inside Telegram.
- 📜 **Chat & Session History (`/chats` / `/resume`)**:
  - Browse past interactive threads and tasks from `session_index.jsonl`.
  - Resume any past conversation with full context.

---

## 🚀 Quick Start Guide

### 1. Create your Telegram Bot
1. Open Telegram on your phone and start a chat with [@BotFather](https://t.me/BotFather).
2. Send `/newbot` and follow the prompts to choose a name and username.
3. Copy the **HTTP API Token** provided by BotFather (e.g. `123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ`).

### 2. Configure the Bot Token
You can either:
- Create a `.env` file from `.env.example`:
  ```ini
  TELEGRAM_BOT_TOKEN=123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ
  DEFAULT_PROJECT_DIR=C:\DEV
  ```
- Or run `python run.py`, and it will prompt you interactively on the console to enter your token (and save it automatically to `.env`).

### 3. Start the Bridge
```powershell
python run.py
```

### 4. Pair Your Phone
1. Open your new bot in Telegram.
2. Send `/start`.
3. The bridge automatically pairs your Telegram user ID as the authorized owner.
4. You are ready to code!

---

## 📖 Command Reference

| Command | Description |
| :--- | :--- |
| `/start` | Open main menu, view active account & project status |
| `/new [prompt]` | Start a new chat session in the active project directory |
| `/resume [id]` | Resume a previous chat session |
| `/chats` | Browse all past chat threads with pagination |
| `/stop` | Stop / cancel currently executing task |
| `/accounts` | View saved accounts and switch between them |
| `/login` | Add / login to a new ChatGPT/Codex account |
| `/projects` | Select active project from `C:\DEV` |
| `/cd <path>` | Set working directory to any folder |
| `/usage` | View quota, rate limits, reset timers, and turns |
| `/help` | Display command help guide |

---

## 🔐 How the Login / Account Switch Works

1. In Telegram, type `/login` or tap `[👤 Accounts] -> [➕ Add / Login Account]`.
2. The bot returns two links:
   - **ChatGPT Desktop Auth**: `https://chatgpt.com/codex/desktop-auth?authorize_url=...`
   - **Direct OpenAI OAuth**: `https://auth.openai.com/oauth/authorize?...`
3. Tap the link on your phone and log in to OpenAI.
4. Your mobile browser will redirect to:
   ```
   http://127.0.0.1:1455/auth/callback?code=ac_IkuTCLFhKag...&state=...
   ```
5. Since `127.0.0.1` cannot load on your phone, **copy the redirect URL** from the browser address bar and send it into the Telegram chat!
6. The bridge intercepts the URL, makes the local HTTP GET request on your PC to port 1455, completes the login exchange, saves the account profile to `data/accounts.json`, and activates it.
7. To switch back or between accounts at any time, tap `/accounts` and click the account button!

---

## 🛠️ Architecture

```
tg-chat-conn/
├── config.py                 # Configuration and bot state loader
├── run.py                    # Main startup CLI script
├── requirements.txt          # Python dependencies
├── .env.example              # Environment variables template
├── core/
│   ├── account_manager.py    # Multi-account vault, OAuth listener callback & token refresh
│   ├── codex_app_server.py   # JSON-RPC 2.0 client to codex app-server --stdio
│   ├── project_manager.py    # Project discovery and directory browser
│   └── usage_tracker.py      # Rate limits, quotas & SQLite statistics
├── bot/
│   ├── tg_bot.py             # Bot initialization and handler registration
│   ├── keyboards.py          # Inline keyboards and navigation menus
│   └── handlers/
│       ├── auth_handlers.py    # Login, account switching & callback interception
│       ├── chat_handlers.py    # Text, turn execution, streaming & photo inputs
│       ├── project_handlers.py # Project selection & directory navigation
│       ├── usage_handlers.py   # Quota and usage display
│       └── approval_handlers.py# Command execution and question approval handling
├── data/
│   ├── accounts.json         # Encrypted/safe multi-account vault
│   └── bot_state.json        # Persistent user state and settings
└── tests/
    └── test_bridge.py        # Automated test suite
```

---

## 🧪 Testing

Run the test suite anytime:
```powershell
python -m unittest tests/test_bridge.py
```
