"""Teclados e menus do Telegram."""

import hashlib
from typing import List, Dict, Any, Optional
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

def path_hash(p: str) -> str:
    """Hash curto para respeitar o limite de callback_data."""
    return hashlib.md5(p.encode("utf-8")).hexdigest()[:8]

def main_menu_keyboard() -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("💬 Nova conversa", callback_data="menu:new_chat"),
            InlineKeyboardButton("💬 Conversas e histórico", callback_data="menu:active_chats")
        ],
        [
            InlineKeyboardButton("📁 Projetos", callback_data="menu:projects")
        ],
        [
            InlineKeyboardButton("👤 Contas / Login", callback_data="menu:accounts"),
            InlineKeyboardButton("📊 Uso e limites", callback_data="menu:usage")
        ],
        [
            InlineKeyboardButton("🤖 Modelo e raciocínio", callback_data="set:pick_model"),
            InlineKeyboardButton("⚙️ Configurações", callback_data="menu:settings")
        ]
    ]
    keyboard.append([InlineKeyboardButton("🔄 Renovações guardadas", callback_data="banked:show")])
    return InlineKeyboardMarkup(keyboard)

def accounts_keyboard(accounts: List[Dict[str, Any]], active_email: Optional[str] = None) -> InlineKeyboardMarkup:
    keyboard = [[InlineKeyboardButton("🌐 Entrar em outra conta por link", callback_data="acc:login")]]
    for acc in accounts:
        email = acc.get("email", "Desconhecido")
        is_active = (email == active_email)
        prefix = "✅ " if is_active else "⚪ "
        name = acc.get("name")
        label = f"{prefix}{email}" + (f" ({name})" if name else "")
        keyboard.append([
            InlineKeyboardButton(label, callback_data=f"acc:switch:{path_hash(email)}")
        ])
    
    keyboard.append([
        InlineKeyboardButton("🔙 Menu", callback_data="menu:main")
    ])
    return InlineKeyboardMarkup(keyboard)

def projects_keyboard(projects: List[Dict[str, Any]], page: int = 0) -> InlineKeyboardMarkup:
    keyboard = []
    page_size = 8
    page = max(0, min(page, max(0, (len(projects) - 1) // page_size)))
    for proj in projects[page * page_size:(page + 1) * page_size]:
        name = proj.get("name")
        p_path = proj.get("path")
        is_active = proj.get("is_active", False)
        prefix = "📁 [Ativo] " if is_active else "📁 "
        keyboard.append([
            InlineKeyboardButton(f"{prefix}{name}", callback_data=f"proj:set:{path_hash(p_path)}")
        ])
    
    nav = []
    if page:
        nav.append(InlineKeyboardButton("◀️ Anterior", callback_data=f"proj:page:{page - 1}"))
    if (page + 1) * page_size < len(projects):
        nav.append(InlineKeyboardButton("Próxima ▶️", callback_data=f"proj:page:{page + 1}"))
    if nav:
        keyboard.append(nav)
    keyboard.append([
        InlineKeyboardButton("📂 Explorar pastas", callback_data="proj:browse:root")
    ])
    keyboard.append([
        InlineKeyboardButton("🔙 Menu", callback_data="menu:main")
    ])
    return InlineKeyboardMarkup(keyboard)

def browse_keyboard(browser_info: Dict[str, Any], path_map: Dict[str, str]) -> InlineKeyboardMarkup:
    keyboard = []
    subdirs = browser_info.get("subdirectories", [])
    current = browser_info.get("current_path", "")
    parent = browser_info.get("parent_path")

    # Adiciona botões para as subpastas
    for d in subdirs[:10]:
        full_sub = f"{current}\\{d}" if "\\" in current else f"{current}/{d}"
        h = path_hash(full_sub)
        path_map[h] = full_sub
        keyboard.append([
            InlineKeyboardButton(f"📁 {d}", callback_data=f"proj:nav:{h}")
        ])

    nav_row = []
    if parent:
        h_parent = path_hash(parent)
        path_map[h_parent] = parent
        nav_row.append(InlineKeyboardButton("⬆️ Subir", callback_data=f"proj:nav:{h_parent}"))
        
    h_curr = path_hash(current)
    path_map[h_curr] = current
    nav_row.append(InlineKeyboardButton("✅ Selecionar pasta", callback_data=f"proj:set:{h_curr}"))
    
    keyboard.append(nav_row)
    keyboard.append([InlineKeyboardButton("🔙 Projetos", callback_data="menu:projects")])
    return InlineKeyboardMarkup(keyboard)

def approval_keyboard(request_id: str) -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("✅ Aprovar", callback_data=f"appr:accept:{request_id}"),
            InlineKeyboardButton("❌ Recusar", callback_data=f"appr:reject:{request_id}")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

def user_input_keyboard(request_id: str, options: List[str]) -> InlineKeyboardMarkup:
    keyboard = []
    for idx, opt in enumerate(options):
        label = opt.get("label", "") if isinstance(opt, dict) else str(opt)
        keyboard.append([
            InlineKeyboardButton(label[:40], callback_data=f"uinput:{request_id}:{idx}")
        ])
    return InlineKeyboardMarkup(keyboard)

def running_task_keyboard(thread_id: str) -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("🛑 Parar tarefa", callback_data=f"task:stop:{thread_id}"),
            InlineKeyboardButton("💬 Conversas", callback_data="menu:active_chats")
        ],
        [InlineKeyboardButton("🤖 Modelo e raciocínio", callback_data="set:pick_model")]
    ]
    return InlineKeyboardMarkup(keyboard)

def queue_action_keyboard(pending_id: str) -> InlineKeyboardMarkup:
    """Ações para mensagens recebidas durante uma tarefa."""
    keyboard = [
        [
            InlineKeyboardButton("⚡ Orientar agora", callback_data=f"qact:steer:{pending_id}"),
            InlineKeyboardButton("📥 Próximo turno", callback_data=f"qact:queue:{pending_id}")
        ],
        [
            InlineKeyboardButton("🛑 Interromper e enviar", callback_data=f"qact:interrupt:{pending_id}"),
            InlineKeyboardButton("❌ Descartar", callback_data=f"qact:discard:{pending_id}")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

def threads_keyboard(threads: List[Dict[str, Any]], page: int = 0, page_size: int = 6) -> InlineKeyboardMarkup:
    keyboard = []
    total = len(threads)
    start = page * page_size
    end = start + page_size
    current_batch = threads[start:end]

    for t in current_batch:
        t_id = t.get("id") or t.get("sessionId")
        name = t.get("previewText") or t.get("preview") or t.get("thread_name") or t.get("name") or f"Conversa {t_id[:8]}"
        name = " ".join(str(name).split())
        keyboard.append([
            InlineKeyboardButton(f"💬 {name[:36]}", callback_data=f"thread:resume:{t_id}")
        ])

    nav_row = []
    if page > 0:
        nav_row.append(InlineKeyboardButton("◀️ Anterior", callback_data=f"threads:page:{page - 1}"))
    if end < total:
        nav_row.append(InlineKeyboardButton("▶️ Próxima", callback_data=f"threads:page:{page + 1}"))
    if nav_row:
        keyboard.append(nav_row)

    keyboard.append([
        InlineKeyboardButton("🔙 Menu", callback_data="menu:main")
    ])
    return InlineKeyboardMarkup(keyboard)

def active_chats_keyboard(chats: Dict[str, Dict[str, Any]], current_thread_id: Optional[str] = None) -> InlineKeyboardMarkup:
    keyboard = []
    for tid, info in sorted(chats.items(), key=lambda item: (item[1].get("project_name", "").lower(), item[1].get("name", "").lower())):
        name = info.get("name", tid[:8])
        proj = info.get("project_name", "")
        status = info.get("display_status", "")
        prefix = "🟢 " if tid == current_thread_id else "⚪ "
        label = f"{prefix}{status}{name}"
        if proj:
            label += f" [{proj}]"
        keyboard.append([
            InlineKeyboardButton(label[:45], callback_data=f"mchat:switch:{tid[:32]}")
        ])
    keyboard.append([
        InlineKeyboardButton("💬 Nova conversa", callback_data="menu:new_chat"),
        InlineKeyboardButton("🔙 Menu", callback_data="menu:main")
    ])
    return InlineKeyboardMarkup(keyboard)

def models_keyboard(models: List[Any], current_model: str, thread_id: Optional[str] = None) -> InlineKeyboardMarkup:
    """Seletor dos modelos disponíveis no servidor."""
    keyboard = []
    for m in models:
        m_id = m.get("id") if isinstance(m, dict) else str(m)
        disp = m.get("displayName") if isinstance(m, dict) else m_id
        is_cur = (m_id == current_model)
        prefix = "✅ " if is_cur else "▫️ "
        label = f"{prefix}{disp}"
        keyboard.append([
            InlineKeyboardButton(label, callback_data=f"mset:model:{thread_id[:12]}:{m_id}" if thread_id else f"mset:model:{m_id}")
        ])
    keyboard.append([
        InlineKeyboardButton("🔙 Configurações", callback_data="menu:settings")
    ])
    return InlineKeyboardMarkup(keyboard)

def settings_keyboard(current_model: str) -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton(f"🤖 Modelo: {current_model}", callback_data="set:pick_model")
        ],
        [
            InlineKeyboardButton("🔙 Menu", callback_data="menu:main")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)


def conversation_keyboard(thread_id=None, unread=False, page=0, total_pages=None):
    rows = []
    if thread_id:
        rows.append([InlineKeyboardButton("📖 Marcar como lida" if unread else "💬 Abrir esta conversa", callback_data=("mchat:read:" if unread else "mchat:switch:") + thread_id[:32])])
    if thread_id:
        navigation = []
        if total_pages is None or page + 1 < total_pages:
            navigation.append(InlineKeyboardButton("◀️ Mais antigas", callback_data=f"history:{thread_id}:{page + 1}"))
        if page:
            navigation.append(InlineKeyboardButton("Recentes ▶️", callback_data=f"history:{thread_id}:{page - 1}"))
        if navigation:
            rows.append(navigation)
        rows.append([InlineKeyboardButton("🤝 Agentes", callback_data=f"agents:{thread_id}"),
                     InlineKeyboardButton("📝 Rascunho", callback_data=f"compose:{thread_id}")])
    return InlineKeyboardMarkup(rows + [
        [InlineKeyboardButton("🤖 Modelo e raciocínio", callback_data="set:pick_model"),
         InlineKeyboardButton("📜 Histórico recente", callback_data=f"history:{thread_id}:0" if thread_id else "thread:context")],
        [InlineKeyboardButton("📋 Conversas", callback_data="menu:active_chats")]
    ])

def reasoning_label(level):
    labels = {"none": "Desligado", "minimal": "Mínimo", "low": "Baixo", "medium": "Médio", "high": "Alto", "xhigh": "Muito alto", "max": "Máximo", "ultra": "Ultra"}
    return labels.get(level, level) if level else "padrão"


def reasoning_keyboard(levels, current):
    rows = [[InlineKeyboardButton(("✅ " if level == current else "▫️ ") + reasoning_label(level),
                                  callback_data=f"mset:effort:{level}")] for level in levels]
    rows.append([InlineKeyboardButton("🤖 Trocar modelo", callback_data="set:pick_model"),
                 InlineKeyboardButton("🔙 Conversa", callback_data="thread:context")])
    return InlineKeyboardMarkup(rows)


def unified_chats_keyboard(chats, selected=None, page=0, page_size=8):
    page = max(0, min(page, max(0, (len(chats) - 1) // page_size)))
    rows = []
    for item in chats[page * page_size:(page + 1) * page_size]:
        tid = item["id"]
        prefix = "● " if tid == selected else ""
        queue = f" 📥{item['queue_count']}" if item.get("queue_count") else ""
        title = " ".join(str(item["name"]).split())
        rows.append([InlineKeyboardButton(f"{prefix}{item.get('display_status', '💬')} {title[:38]}{queue}", callback_data=f"thread:resume:{tid}")])
    nav = []
    if page:
        nav.append(InlineKeyboardButton("◀️ Anterior", callback_data=f"threads:page:{page - 1}"))
    if (page + 1) * page_size < len(chats):
        nav.append(InlineKeyboardButton("Próxima ▶️", callback_data=f"threads:page:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton("🔄 Atualizar", callback_data=f"threads:page:{page}"),
                 InlineKeyboardButton("➕ Nova conversa", callback_data="menu:new_chat")])
    rows.append([InlineKeyboardButton("🏠 Menu", callback_data="menu:main")])
    return InlineKeyboardMarkup(rows)
