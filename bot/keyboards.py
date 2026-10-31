"""Telegram Inline Keyboards and Menus."""

import hashlib
from typing import List, Dict, Any, Optional
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

def path_hash(p: str) -> str:
    """Short hash for callback_data string limits."""
    return hashlib.md5(p.encode("utf-8")).hexdigest()[:8]

def main_menu_keyboard() -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("💬 New Chat", callback_data="menu:new_chat"),
            InlineKeyboardButton("🔄 Resume Chat", callback_data="menu:resume_chat")
        ],
        [
            InlineKeyboardButton("📁 Projects", callback_data="menu:projects"),
            InlineKeyboardButton("👤 Accounts", callback_data="menu:accounts")
        ],
        [
            InlineKeyboardButton("📊 Usage & Quota", callback_data="menu:usage"),
            InlineKeyboardButton("⚙️ Settings", callback_data="menu:settings")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

def accounts_keyboard(accounts: List[Dict[str, Any]], active_email: Optional[str] = None) -> InlineKeyboardMarkup:
    keyboard = []
    for acc in accounts:
        email = acc.get("email", "Unknown")
        is_active = (email == active_email)
        prefix = "✅ " if is_active else "⚪ "
        name = acc.get("name")
        label = f"{prefix}{email}" + (f" ({name})" if name else "")
        keyboard.append([
            InlineKeyboardButton(label, callback_data=f"acc:switch:{path_hash(email)}")
        ])
    
    keyboard.append([
        InlineKeyboardButton("➕ Add / Login Account", callback_data="acc:login")
    ])
    keyboard.append([
        InlineKeyboardButton("🔙 Main Menu", callback_data="menu:main")
    ])
    return InlineKeyboardMarkup(keyboard)

def projects_keyboard(projects: List[Dict[str, Any]]) -> InlineKeyboardMarkup:
    keyboard = []
    for proj in projects[:8]:  # show up to 8 projects
        name = proj.get("name")
        p_path = proj.get("path")
        is_active = proj.get("is_active", False)
        prefix = "📁 [Active] " if is_active else "📁 "
        keyboard.append([
            InlineKeyboardButton(f"{prefix}{name}", callback_data=f"proj:set:{path_hash(p_path)}")
        ])
    
    keyboard.append([
        InlineKeyboardButton("📂 Browse Folders", callback_data="proj:browse:root")
    ])
    keyboard.append([
        InlineKeyboardButton("🔙 Main Menu", callback_data="menu:main")
    ])
    return InlineKeyboardMarkup(keyboard)

def browse_keyboard(browser_info: Dict[str, Any], path_map: Dict[str, str]) -> InlineKeyboardMarkup:
    keyboard = []
    subdirs = browser_info.get("subdirectories", [])
    current = browser_info.get("current_path", "")
    parent = browser_info.get("parent_path")

    # Add buttons for subdirectories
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
        nav_row.append(InlineKeyboardButton("⬆️ Up", callback_data=f"proj:nav:{h_parent}"))
        
    h_curr = path_hash(current)
    path_map[h_curr] = current
    nav_row.append(InlineKeyboardButton("✅ Select Here", callback_data=f"proj:set:{h_curr}"))
    
    keyboard.append(nav_row)
    keyboard.append([InlineKeyboardButton("🔙 Projects", callback_data="menu:projects")])
    return InlineKeyboardMarkup(keyboard)

def approval_keyboard(request_id: str) -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("✅ Approve", callback_data=f"appr:accept:{request_id}"),
            InlineKeyboardButton("❌ Reject", callback_data=f"appr:reject:{request_id}")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

def user_input_keyboard(request_id: str, options: List[str]) -> InlineKeyboardMarkup:
    keyboard = []
    for idx, opt in enumerate(options):
        keyboard.append([
            InlineKeyboardButton(opt[:40], callback_data=f"uinput:{request_id}:{idx}")
        ])
    return InlineKeyboardMarkup(keyboard)

def running_task_keyboard(thread_id: str) -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("🛑 Stop Task", callback_data=f"task:stop:{thread_id}")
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
        name = t.get("thread_name") or t.get("name") or t.get("previewText") or f"Thread {t_id[:8]}"
        keyboard.append([
            InlineKeyboardButton(f"💬 {name[:36]}", callback_data=f"thread:resume:{t_id}")
        ])

    nav_row = []
    if page > 0:
        nav_row.append(InlineKeyboardButton("◀️ Prev", callback_data=f"threads:page:{page - 1}"))
    if end < total:
        nav_row.append(InlineKeyboardButton("▶️ Next", callback_data=f"threads:page:{page + 1}"))
    if nav_row:
        keyboard.append(nav_row)

    keyboard.append([
        InlineKeyboardButton("🔙 Main Menu", callback_data="menu:main")
    ])
    return InlineKeyboardMarkup(keyboard)

def settings_keyboard(current_model: str, current_sandbox: str, current_approval: str) -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton(f"🤖 Model: {current_model}", callback_data="set:toggle_model")
        ],
        [
            InlineKeyboardButton(f"🛡️ Sandbox: {current_sandbox}", callback_data="set:toggle_sandbox")
        ],
        [
            InlineKeyboardButton(f"⚡ Approvals: {current_approval}", callback_data="set:toggle_approval")
        ],
        [
            InlineKeyboardButton("🔙 Main Menu", callback_data="menu:main")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)
